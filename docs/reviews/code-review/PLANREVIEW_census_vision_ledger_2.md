# Plan review 2 of 2: adversarial build-prediction

Plan: `docs/planning/PLANNING_census_vision_comparison_and_ledger_availability.md` (2026-11-29, unreviewed).
Framing: "what will the builder get wrong reading this?" Other reviews were not read.
Reviewer reads: `PRESENCE_ARCHITECTURE_STATE_OF_PLAY.md` and `SENSOR_FLEET_CLASSES.md` read completely before review
(CLAUDE.md 5c). Code read on develop @ 416ea0d9d: `crossing_ledger.py` (whole), `crossing_vision.py` (ctor, setup,
teardown, ledger wiring 1788-2180, flead 2351-2410, module setup/teardown), `camera_census.py` 6940-7005,
`census_deconflict.py`, `sensor.py` 4268-4360, `transit_validator.py` 1202 / 1431, `database.log_memory_episode`,
HA core `config_entries.py` shutdown + `helpers/storage.py` delay-save + `recorder/core.py` state-row path
(installed `.venv-ha`).

**Verdict: FIX-PLAN.** Ship 1 (D0/D1/D2c) is close; one HIGH on D2c. Ship 2 (D2a/D2b) has three HIGH build traps,
one of which makes the restore guard pass vacuously, and one reachable wrong-anchor case the plan does not name.
INV-TRUST-IDENTICAL itself I could not falsify while `CROSSING_VISION_AWARENESS_VISION_LEADS` is False
(`census_deconflict.py` `aware = vis if vision_leads else guest_cam`; `CROSSING_VISION_CONSUMER_CLASSES` = {display},
`const.py:7522`). The findings below break the other invariants, or outputs that are "not trust" but still differ
from today: pages, bar-a inputs, recorder rows.

## HIGH

**H1. D2a door guard names the wrong object, and an empty guard set passes vacuously.** The plan says
"REUSE `TransitValidator.door_entry_entities()` (`transit_validator.py:1431`)". Line 1431 belongs to
`EgressDirectionTracker` (class at `:1202`; `TransitValidator` is at `:303` and has no such method). This is the same
wrong-object trap as presence doc §1 row "CORRECTION 2026-11-09, LOCK-ENTRY-AREAS-WRONG-OBJECT-1". Built as written,
`hass.data[DOMAIN]["transit_validator"].door_entry_entities()` raises AttributeError. A defensive builder catches
it, ends up with an empty guard set, sees "no state change on any door-guard entity", and restores with no
door guard at all. Two more ways to pass vacuously: a guard entity that the recorder excludes
(`RUNBOOK_recorder_excludes.md`), and a garage overhead door that is a `cover`, not a contact. In all three the
recorder shows nothing. Fix in the plan: name `hass.data[DOMAIN]["egress_tracker"]`. Add an INV-RESTORE-NO-INVENT
conjunct: "guard set non-empty AND every guard entity is recorded (recorder entity filter) AND covers are included."
An empty or unrecorded guard means reject (`restore_rejected:no_guard`). Tests:
`test_restore_rejected_empty_guard`, `test_restore_rejected_guard_not_recorded`.

**H2. A clean restart never calls `async_teardown`, so "save in teardown" is a dead path.** HA stop does not unload
config entries. `ConfigEntries._async_shutdown` only cancels setup retries (`config_entries.py:931-940`,
`:2176-2186`). `async_teardown_crossing_vision` runs only on entry unload (`__init__.py:5946`). On a restart, the
last snapshot is whatever `Store` flushes at `EVENT_HOMEASSISTANT_FINAL_WRITE`. Store flushes a pending
`async_delay_save` there and calls `data_func()` at that moment (`helpers/storage.py:541-571`). The plan must say:
`async_delay_save(self._snapshot, delay)` with a callable that builds the snapshot, including `saved_at` and
`quiescent`, when it is called. A dict computed at schedule time does not work. Also require one outstanding
delay-save at all times while known, so FINAL_WRITE always writes a fresh snapshot. Otherwise the restart gap is
"time since last heartbeat", up to 120 s of unseen terms. A builder who trusts the plan writes
`test_restore_known_when_quiet_and_short_gap` through `async_teardown` and passes in-suite, and the restore never
fires live except after a reload. Also say what happens on entry RELOAD: `async_setup_crossing_vision` tears down the
old instance and constructs a new one with the same Store key (`crossing_vision.py:2436-2455`). The old instance
must `await store.async_save(...)` in teardown and cancel its pending delay-save before the new instance loads.
Otherwise the new instance can load a stale file while the old timer writes after it.

**H3. Restore decision vs boot order: the ledger can be `known` while the term producers are not yet running.**
Crossing vision is set up in the integration entry (`__init__.py:3602`), before the coordinator manager, the egress
tracker and the census. The plan bounds the restore task by `RESTORE_TIMEOUT_S` 60 s from `async_setup`. It
measures the gap to "`first_eval_after_boot`", a term the plan never defines; the 11-17 audit measured URA boot lag
at 380-491 s to the first census snapshot. Reachable repro: restart at t0, restore decided at t0+40 s with door guard
window `[saved_at, t0+100 s]`. The egress tracker comes up at t0+300 s. A guest leaves through the front door at
t0+200 s: the egress tracker never sees the crossing, the recorder door guard window has already closed, and the
ledger is `known` with the guest still counted. INV-RESTORE-NO-INVENT does not cover it, because its "no term between
boot and decision" conjunct is about terms, and here no term exists. Fix: decide the restore only after
(a) the first `census_tick` (which also gives `_R`), and (b) the egress tracker reports it is subscribed. Extend the
door-guard window to that decision time + pad. Define the gap as `decision_ts - saved_at`. Drop "first eval after
boot" and set `TIMEOUT_S` to cover only the recorder read, not the boot wait. Remove the "<= 491 s boot lag" margin
claim, or recompute it against this decision point.

**H4. D2b counts a resident's own bedroom as a guest bedroom when the resident's phone is elsewhere (unnamed
wrong-anchor, R5).** Guest-candidate = "`room_type = bedroom` where no home resident is located". Location is BLE
(`PersonCoordinator.get_persons_in_room`). §4.1 approximated this by assuming each resident sleeps in their own
bedroom, so the 5-of-5 fixture match never tested this case. Reachable repro, legal and common: Jaya's phone charges
in the Living Room, so she is located there (home and located, the anchor conjunct passes). Jaya sleeps in Jaya
Bedroom, where the ZG-204ZK holds her. Jaya Bedroom has no located resident, and its URA occupancy is held, so it
counts as guest-occupied: G += 1, `L = R + 1`, a phantom guest until the next anchor (no empty anchor fires on this
house). The same happens to the Master if both Oji's and Ezinne's phones are out of the room. Prior art exists: per
person `own_rooms` (`person_profiles.own_rooms`, used by `music_following.py:961`). Fix: candidates = bedrooms that
are no resident's own room (profile) AND have no located resident. A resident whose own-room profile is unset
blocks the night anchor (fail safe). D0 must model per-resident location from the recorder, not the
"residents in own rooms" assumption, and report the nights where it differs. Add
`test_night_anchor_resident_own_room_not_counted_when_phone_elsewhere`.

**H5. D2c attributes add recorder `states` rows. "Unrecorded" does not prevent that.** In
`recorder/core.py` `_process_state_changed_event_into_session`, every `state_changed` event inserts a `States` row.
`_unrecorded_attributes` only keeps those keys out of `state_attributes`. Today the people-around sensor's
attributes change rarely (`sensor.py:4283-4330`). D2c adds `ledger_holders` (top 5 ranked by `_holder_counts`, whose
order changes as counts move), `ledger_night_blocked` (first failing conjunct, recomputed every eval and flipping
all evening) and `ledger_unknown_reason`. Each change is a new states row, which is exactly the
RECORDER-WRITE-RATE-ATTENUATION-1 class the plan cites as its reason for rejecting the security-diagnostic route.
The Live criterion ("shared_attrs key set unchanged") cannot see the row rate. Fix: put the volatile fields on a
diagnostics accessor or a disabled-by-default diagnostic entity. Alternatively, quantize them (holders as a sorted
set, not a ranking; `night_blocked` only while the house state is in the night set) and add a Live criterion: states
rows/day for `sensor.ura_census_people_around` before vs after, within +X %.

## MEDIUM

**M1. `_anchor()` is shared state. Reusing it for the night kind silently changes four empty-anchor consumers the
plan does not list (Bug Class #53).** `crossing_ledger.py:515-539` and `crossing_vision.py:2058-2073`:
1. `residue = before - self._R`. For a night anchor the residue must be `before - (R + G)`. Otherwise every
   night anchor reports a residue of G (a correct ledger with one guest reads as drift of 1).
2. `_changed_since_anchor = False`. The next EMPTY anchor then reads `independent=False` and drops out of bar a,
   which the plan says counts independent empty anchors only.
3. `self._t_start = now` resets the empty anchor's window. The plan says "empty predicate, its window ...
   unchanged"; this breaks `test_empty_anchor_unchanged_golden` whenever both run.
4. In the wiring: `_anchor_residues.append` (bar a input for `flead_regression`), `_holder_counts.clear()`
   (anchor-zero page text), and `anchor_zero_due` (re-armed by `last_anchor_ts`), so a night anchor silences
   `crossing_ledger_anchor_zero` ("no empty-house anchor in 48 h").

The plan must list each of these and decide. Recommended: night anchors do not touch `_t_start`; keep a separate
`_changed_since_empty_anchor`; compute residue against the anchored value; tag residues by kind and feed bar a only
EMPTY ones; decide explicitly whether a night anchor re-arms the anchor-zero page (the page text says
"empty-house"). Each choice needs a mutation-anchored test.

**M2. §2 and the D2b table disagree on what makes a bedroom "guest-occupied".** §2 says "URA room occupancy held,
OR any motion/occupancy on edge since SLEEP", and also "a held sensor in a non-resident bedroom makes that bedroom
guest-occupied", which means raw Tier-1 levels. The D2b table says "Room-level URA occupancy is the signal, not raw
mmWave". The two differ exactly where R4 lives. Room `STATE_OCCUPIED` excludes P22 / chatter / duty-cycle
stuck inputs (S1); a raw held level does not. P3-D8 already ignores stuck-excluded inputs only for the empty
anchor's held set. Also, the D0 fixture for GB2 uses `binary_sensor.guest_bedroom_2_guest_bedroom_2_hvac_occupied`
(HVAC hold, 30-min bedroom night tail), which is neither signal, so the fixture does not test the build's input.
Fix: pick one rule (recommend room `STATE_OCCUPIED` via the room coordinator, plus the motion latch), delete the
other sentence, and rebuild the GB2 fixture leg on the same signal.

**M3. The motion latch has no restart or flap semantics.** It is RAM, "since the current SLEEP began", "cleared when
the house leaves SLEEP". Three gaps:
- After a restart mid-SLEEP the latch is empty and the SLEEP start is unknown (house state is restored from
  Store). A motion-class-only guest who lies still after boot reads G = 0, and the anchor erases them.
- A SLEEP -> WAKING -> SLEEP flap on a 3 am bathroom trip clears the latch.
- With `NIGHT_ANCHOR_HOUSE_STATES` set to anything other than {sleep}, "SLEEP" vs "the knob set" is ambiguous.

Fix: the night anchor is eligible only when the latch has observed since the start of the night-set episode in this
process (else `night_blocked:latch_incomplete`). Key the latch to the knob set, not the literal SLEEP. Add
`test_night_anchor_blocked_after_restart_mid_sleep`. Name the guest-asleep-before-SLEEP-entry case (ZV-only room,
no pulse after SLEEP entry) as residual R6, or seed the latch at SLEEP entry from the room's last-on timestamp.

**M4. In-flight crossings escape the night window.** Term latency is up to `CROSSING_VISION_TIMEOUT_S` 90 +
`EVENT_END_WAIT_S` 120 = 210 s (`const.py:3771`, `:3777`). The night predicate's "no entry or exit term" sees a
term only when it arrives. A guest leaves at fire minus 120 s; the anchor fires counting their bedroom (the motion
latch persists all night); the exit term then arrives with `e_ts < last_anchor_ts` and is recorded `late`, not
applied (`crossing_ledger.py:416-418`). The result is a phantom guest for at least 24 h. Bodies at the door camera may
reset the window, but only if `_last_house_camera_bodies` includes the egress cameras; the plan must verify that,
not assume it. Fix: block the night anchor while `_pending() > 0` (open vision requests), or while any egress
crossing E falls within `reconcile_delay_s` of now. Note also that the core has only `_entry_since_sample` today; the
exit flag is new and must not change the empty predicate (empty anchors ignore exits by design, review A-MED-2).

**M5. The race between restore and the switch is unspecified.** The restore awaits the recorder while
`_ledger_disabled()` may run (switch off, kill, cap 0) and call `set_unknown`. Restore then completes and sets
`known`, overriding the switch-off. A term arriving during `restore_pending` must also be captured in the wiring
(`_ledger_terms`): an exit while unknown leaves no trace in the core (`apply_term` returns `applied=False` and stores
nothing), so a core-only check misses it. The same applies to departures: `note_departure` returns None while
unknown, so a resident who leaves during the gap is dropped. At the first census tick R is lower, the restored `L` is
not, and `guest_vis = L - R` invents a guest. Fix: after the await, re-check `_ledger_enabled_now()` and that the
state is still `restore_pending`. Add conjuncts "no residency departure or arrival edge in [saved_at, decision]"
(residency records, or person.* history from the recorder) and "no term of either direction since boot".

**M6. D1 placement can break the census evaluation.** `_compute_awareness` (`camera_census.py:6956-7005`) has one
try that falls back to case D. If the D1 tuple build (reading `L`, `R`, `unknown_reason` and holders from `cv`; these
are NOT locals there, contrary to §0.2) is put after the try, an exception propagates into
`_apply_enhanced_house_census` and kills the trust tick. If it is put inside the try, a D1 failure flips awareness to
case D (allowed fields only, but a needless change). Specify: a separate `try/except` after the return dict is
built; one NEW never-raising accessor on `cv` for `(L, R, unknown_reason, anchor_kind, last_anchor, holders)`; the
spawned write is tracked by an owner named in the plan (PersonCensus task set, gathered in its teardown). Also
`guest_vis_raw` must be defined as the `_ledger_tick` return before the `healthy` gate.

**M7. `memory_episodes` grows with no retention.** §0.2 confirms there is no prune (24,320 rows since 08-02). D1 adds
up to 1,464/day and typically 30-350/day forever. Either add a retention for `census_awareness_series` (rung 1) or
record the explicit non-goal plus a size trip-wire. Not a write-queue risk (one row/min max, `window_dedup=False`,
so no SELECT in `log_memory_episode`), but unbounded.

## LOW

- **L1.** §7 names `INV-NIGHT-ANCHOR-GATED` as D's target, but §2 defines `INV-NIGHT-ANCHOR-VALUE`. Reviewer D will
  not know which to falsify. Use one name.
- **L2.** The D1 "discriminating" criterion (`guest_cam` null = a broken tuple) cannot happen: `guest_cam` is an
  int argument. Use "`L` null while `ledger_state=known`" as the sentinel.
- **L3.** `_changed_since_anchor`, `terms_today` and `reconciled_today` are not in the D2a snapshot. After a restore
  the next anchor is always `independent=True`, so bar a counts one extra anchor per restart. Persist the flag.
- **L4.** The `_R_prev` restore plus the boot settle produce a transient phantom `guest_vis = L - R` while R reads
  low (BLE not settled). Display only, but D1 records it as a disagreement at every restart. Gate D1's
  "known" rows on presence boot settle, or tag them `in_boot_window`.
- **L5.** Magic numbers with no knob: "top 5 holders" (D1, D2c; reuse whatever `snapshot()` uses, or name it).
- **L6.** Marginal benefit: `CONF_ROOM_NIGHT_GUESTS_ASSUMED` (rung 2, adds a room options-flow field) has no current
  room that needs it (no double guest room in the fixture or config). The default 1 and the cap 2 already cover the
  operator's statement. Park it with the trigger "a room observed with 2 guests on >= 2 nights". §6 also says
  `PER_ROOM_DEFAULT` 0 = estimate off, while §2's formula uses the per-room value, so the 0 semantics are stated
  twice in different words.
- **L7.** `saved_at <= now` uses the wall clock (`_epoch` = `dt_util.utcnow().timestamp()`). An NTP step at boot can
  reject a valid snapshot (fails safe). Note it as an accepted residual, not a bug.
- **L8.** Recorder commit lag on reload: the recorder commit interval (default 5 s) means a door change seconds
  before the restore read may not be in the DB yet. Add a `recorder.get_instance(hass).async_block_till_done()`
  before the read, or a pad before `saved_at`.

## Knob check

All D1 / D2a / D2b numbers have a name and a rung except L5 (top-N holders). The D0 go/no-go (>= 3 of 7) and the §8
gate (one week, known share >= 90 %) are process gates, which is acceptable. Needed by the fixes above: a guard-empty
rule (no number), the D1 retention (M7), and the night latch eligibility (no number).

## What the builder will most likely get wrong (ranked)

1. Wire the door guard to `TransitValidator` and swallow the error, so restore runs with no guard (H1).
2. Save in `async_teardown` only, so no restore after a restart (H2).
3. Call `_anchor()` unchanged for night anchors: residue off by G, bar a polluted, anchor-zero page silenced (M1).
4. Use located-resident-only exclusion, so a phantom guest appears whenever a phone is off-room (H4).
5. Decide the restore at setup + 60 s, before the egress tracker and census exist (H3).
