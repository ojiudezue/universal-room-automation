# PLAN REVIEW 1 of 2: census vision comparison + ledger availability

Plan: `docs/planning/PLANNING_census_vision_comparison_and_ledger_availability.md` (2026-11-29, develop @ 416ea0d9d).
Framing: completeness + goal fidelity (G). Tier 3 plan review 1.
Mandatory reads done completely: `docs/Coordinator/PRESENCE_ARCHITECTURE_STATE_OF_PLAY.md` (all 1225 lines) and
`docs/architecture/SENSOR_FLEET_CLASSES.md`. Nothing below re-asserts a §10 corrections-ledger claim.

**Verdict: FIX-PLAN.** 3 HIGH, 6 MEDIUM, 5 LOW. The goals are delivered in substance: vision stays off the lead, the
comparisons persist, the night anchor resets with guests present (+1 per guest room, cap 2), the motion check is in,
and the reuse table is mostly honest. The HIGHs are sites the plan says are unchanged but that the `_anchor()` reuse
does change, plus two REUSEs that point at the wrong producer.

## HIGH

**H1. Reusing `_anchor()` for the night anchor changes the empty anchor, bar a and the anchor-zero trip-wire, contrary
to §5 D2b and §12.** The plan says the empty anchor's window, INV-P2-DISCHARGE and bar a are unchanged
(`§5 D2b`, `§0.3`, `§12 "The gates are fine"`). `_anchor()` (`crossing_ledger.py:515-539`) has side effects the
night kind would inherit:
- `self._t_start = now` (:528): it restarts the EMPTY anchor's window, so every night anchor delays the next empty
  anchor by up to 900 s. The plan's separate `_t_night_start` does not stop this.
- `independent = self._changed_since_anchor; self._changed_since_anchor = False` (:534-535): a night anchor uses up
  the independence flag, so the next empty anchor with no term in between is written `independent=False` and drops
  out of bar a.
- residue = `before - self._R` (:517): for a night anchor the comparison value is `R + G`, so a correct ledger
  carrying one guest logs residue +1.
- `crossing_vision.py:2064` appends `ev.residue` for ANY `KIND_ANCHOR` with `independent`. Bar a takes night
  residues unless this site filters on `anchor_kind`. The plan never lists this site.
- `_anchor_zero_latched = False` (:533) and `anchor_zero_due` (:605-618, `since = last_anchor_ts`): night anchors
  re-arm and silence `crossing_ledger_anchor_zero`, which is the trip-wire for an empty-anchor drought. Decide
  whether it now means "any anchor" or "empty anchor", and say which.
- `_holder_counts.clear()` (`crossing_vision.py:2061-2063`) runs on any anchor and wipes the empty-anchor holder
  tally that D2c shows.
Fix: give `_anchor` an explicit `kind` and `value`. For `night`, leave `_t_start`, `_changed_since_anchor` and the
anchor-zero latch alone (or define their night semantics). Compute residue against the anchored value. Filter
:2064 and the bar-a / bar-e scorer by kind. Add these sites to the emission enumeration, each with a
mutation-anchored test.

**H2. D2a's door guard points at the wrong object and the wrong kind of entity.** §0.2 row "Restore door guard
entities" says `TransitValidator.door_entry_entities()` (`transit_validator.py:1431`). That method belongs to
`EgressDirectionTracker` (class at `:1202`). This is the same wrong-object read as presence doc §10 / §1 (the
LOCK-ENTRY-AREAS-WRONG-OBJECT-1 correction). It also returns egress CAMERA entities plus door-interior neighbour
cameras (`:1431-1438`), not door contacts. For the exterior contacts the plan only says "from the same config the
11-17 audit resolved", with no getter. The door guard is the real safety (§5 D2a.3), so INV-RESTORE-NO-INVENT is
under-specified at its load-bearing conjunct. Fix: name the owner (`hass.data[DOMAIN]["egress_tracker"]`). Name the
exterior-contact source by file:line (security entry sensors config key, `door_type=egress` room `door_sensor`).
State whether a camera state change counts as door activity. Add a test where the guard set resolves empty, which
must reject (empty is not quiet).

**H3. The night anchor reads residents' rooms through the wrong producer (operator clarification on reuse).**
"Every rostered resident home and located" plus "resident-located rooms" REUSE `get_persons_in_room`
(`person_coordinator.py:2504`). That is an alias of `get_room_occupants`: every tracking status, STALE included, and
no phone-left-behind cut. The contract read for "who is in this room" is
`persons_in_room(room, *, active_only=...)` (`:2508-2516`, G6): it cuts phone-left-behind and, with `active_only`,
drops STALE. With the alias:
- a resident whose phone is on a guest-room nightstand marks that room "resident-located", so a guest there is not
  counted (an unnamed R1 variant);
- a STALE resident location passes the "located" conjunct the plan says must fail safe.
`get_person_location` (`:2220`) has the same problem for "located". Fix: REUSE `persons_in_room(..., active_only=True)`
and define "located" as ACTIVE plus not phone-left-behind. Otherwise justify the alias in the plan.

## MEDIUM

**M1. Bar e changes meaning.** The plan sells D2 as producing "known >= 90 %" for bar e (§0 operator decisions),
and the operator said "the gates are fine". Bar e (`crossing_vision.py:~2370`, `_known_samples` at :2066) would then
pass on time the ledger spends known because of an assumed G (1 per room) and a restored snapshot. That can open
F-LEAD's evidence gate on assumption-based anchors, so a risk reduction changes what the gate certifies. Fix: tag
`_known_samples` by the kind of the last anchor (empty / night / restore) and report bar e split by kind. Keep the
bar value unchanged and say in §12 what bar e certifies after this ship.

**M2. A parked trigger this cycle fires is not handled.** `PLANNING_vision_interior_sightings.md:317` parks ship F
on F-K (known share >= 0.25 over 7 days). D2b is built to push known share far past that, mostly on night-anchor
time. §0.3 says "ship F is not changed", but the trigger will fire on a different basis than F-K was written for.
Also not cited: `PLANNING_crossing_vision.md:299` "No replay (parked; revival: median anchor gap > 24 h)". That is the
restore park, and its trigger has fired (0 anchors in 9 days). Fix: cite both. For ship F, state whether F-K counts
night-anchor known time (link to M1).

**M3. The fixture measured GB2 with a different producer from the one the build reads.** §4.1 says GB2 was read
via `binary_sensor.guest_bedroom_2_guest_bedroom_2_hvac_occupied`. That is the HVAC hold (30-min bedroom night
tail), not room `STATE_OCCUPIED` (`binary_sensor.py:264`/`:424`), which is the build's REUSE. "GB2 = 0 every night"
was therefore measured on other semantics. Fix: D0 reads the same room-occupancy producer for every bedroom. If its
entity is recorder-excluded, say so, check `RUNBOOK_recorder_excludes.md`, and record the substitute's semantic gap.

**M4. Room `STATE_OCCUPIED` as the guest signal: the plan names some inherited hold sources, not all.** It
inherits the BLE chain hold and absence grace (§4.6; a resident's BLE bleed into a guest room), the camera
override, `switch.<room>_override_occupied`, and the GB1/GB2 fan + MS600 phantom (presence doc §6 item 3, "no
fan-immune witness"). R4 names phantom holds only. The REUSE fits (operator: reuse; room-level fusion beats raw
mmWave, GB1 data). Fix: add override-occupied and BLE-held ticks to R4. Consider a cheap exclusion: a room whose
`occupancy_source` this tick is `ble` only, or an override, does not count. That reads existing data and adds no
machinery.

**M5. `memory_episodes` has no retention, and D1 adds up to 1,464 rows/day.** §0.2's grep found no prune (24,320
rows since 08-02). D1 at its ceiling adds about 500k rows/year to a table that other DAOs scan by type. Fix: state
the expected rate (30-350/day), and add a retention line for this type or a non-goal with a revival trigger. No
schema change is needed; a prune DAO goes through the write queue in batches.

**M6. The per-room knob `CONF_ROOM_NIGHT_GUESTS_ASSUMED` (rung 2) does not pay for itself (marginal benefit).** It
adds a room options-flow field (config_flow is a large state machine), only GB1/GB2 hold guests, and the operator's
statement ("usually 1, occasionally max 2") is satisfied by default 1 + cap 2. Fix: drop it, or make it a rung-1
module mapping keyed by room entry_id. Park the options-flow field with a trigger ("a room measured holding 2
guests on >= 3 nights").

## LOW

- **L1.** §0.2 says the D1 values "are all locals" in `_compute_awareness`. `L`, `R` (as the ledger stored it),
  `unknown_reason`, `last_anchor` and `anchor_kind` are not (`camera_census.py:6956-7002`). Route D1 through D2c's
  `ledger_diagnostics()` accessor so there is one read, and ship that accessor in Ship 1.
- **L2.** D1 spawns from a sync census path (`camera_census.py:6885`). Name the spawn helper, the tracked set and the
  cancellation in PersonCensus teardown. Writer-health gating is keyed to the crossing switch, but D1 also writes
  while the switch is off (`status="switch_off"`). Gate it on `CENSUS_AWARENESS_SERIES_ENABLED` and enhanced census
  instead.
- **L3.** Invariant names drift: §7 says `INV-NIGHT-ANCHOR-GATED`, §2 defines `INV-NIGHT-ANCHOR-VALUE`.
- **L4.** With `GUEST_NIGHT_STAY_RULE_ENABLED` False, GUEST holds all night (presence doc §7) and the night anchor
  never fires on guest nights. Name this as a residual.
- **L5.** No-restart-while-sleeping constraint: Ship 2's live check for D2a ("next planned restart") and its deploy
  should say the restart happens awake (memory `feedback_no_restart_during_sleep`). Ship 2's deploy itself is a
  restart.

## Re-enumeration results (what was verified)

- Awareness readers: `sensor.py` `_CensusAwarenessSensor` (`:4269-4350`, unrecorded attrs), `census_view.py:111-122`,
  `presence.get_house_census` (`:6112`), music following `cls="comfort"` (`music_following.py:1067`, reads trust
  because `CROSSING_VISION_CONSUMER_CLASSES = {display}`, `const.py:7522`). No house-state, NM or `census_snapshots`
  reader of `aware_*`. INV-TRUST-IDENTICAL is sound as written.
- `SIGNAL_CENSUS_UPDATED` payload (`camera_census.py:1944+`) carries trust fields, not `aware_*`. Matches the invariant.
- Ledger writers and readers: `evaluate` / `census_tick` / `judge_reconcile` / `_anchor` (`crossing_ledger.py`), and
  the wiring `_on_ledger_eval` (`crossing_vision.py:2047-2073`), `_on_substrate_edge` (`:1990`; it drops `room_name`
  today, so the motion latch has to change it, which is fine), and `_on_residency_event` (`:2000`). The new sites are
  in H1.
- REUSE claims verified at the cited lines: `log_memory_episode` (`database.py:10700`, `window_dedup`), table
  `:2001`, `MEMORY_EPISODE_TYPES` `:7075`, writer-backed `:7168`, gated map `:7283`, `CONF_ROOM_TYPE` `:457`,
  `ROOM_TYPE_BEDROOM` `:583`, `CONF_ROOM_IS_GUEST_ROOM` `:463`, VISION_LEADS False `:7566`, `tier1_entity_ids`
  (`occupancy_substrate.py:1025`), `get_residents_home` (`presence.py:5518`), `_update_visitors_present` (`:7140`),
  `_guest_stay_active` (`:7042`), `resolve_room_entity_id` (`room_entities.py:186`). Wrong: H2 and H3.
- BUILD justifications: `room_for_entity` getter, motion-since-sleep latch, ledger `Store`, `restore()`. Each is
  justified by a 0-hit grep and is small. Accepted.

## Goal fidelity (framing G)

| Operator said | Delivered? | Note |
|---|---|---|
| leave it off the lead; comparisons useful | yes | D1 + INV-TRUST-IDENTICAL; M1 (bar e) is the drift risk |
| another reset besides empty house, e.g. at night | yes | D2b, with H1 fixed so the empty anchor really is unchanged |
| reset with a guest: +1 avg, max 2 | yes | default 1, cap 2; M6 simplifies |
| reuse our machineries | mostly | H2 and H3 are wrong producers; M3 is a fixture producer mismatch |
| motion check | yes | latch on substrate edges |
| history so vision can inform and eventually replace | yes | D1 + query script; M5 is retention |

Hard constraints: vision off-lead holds. Trust outputs stay byte-identical. Registry, not names, holds (bedrooms come
from `CONF_ROOM_TYPE`; the probe's name grouping is probe-only and stated as such). No restart while the house
sleeps: L5.
