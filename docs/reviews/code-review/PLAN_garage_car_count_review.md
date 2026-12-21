# Plan review: PLANNING_garage_car_count.md (Tier 2 elevated, one pass, two framings)

Base read: worktree `.claude/worktrees/release-v51093/release-v5.109.3` @ 7187504be. Read-only, greps only, no pytest.
Mandatory docs: `SENSOR_FLEET_CLASSES.md` read completely. `PRESENCE_ARCHITECTURE_STATE_OF_PLAY.md` read in the
sections that touch this plan (DEAD INPUT HOLDS rule + S2/3b camera stream health, room-camera/census/sighting
lines, §10 ledger headers); not every one of its 1268 lines. Manual §5.5 consumer classes applied via the plan's §3.

Verdict: **FIX-IN-PLAN before build.** 2 HIGH, 6 MEDIUM, 3 LOW.

## Framing 1 — completeness + build prediction

**HIGH-1 (source blind to parked cars; D2 design assumes a level it may never get).** Live: both
`garage_*_2` car_count read 0 after tracking was enabled at 03:27 with two EVs parked in Garage A. The whole D2
model is "stable level N -> N-1". If the count never sees a car that was parked before tracking started (or after a
Frigate/HA restart), the level is 0 with cars present; a departing car shows as 0 -> 1 (moving, < 90 s) -> 0, which
under the 90 s settle is no stable change at all, so D2 never fires; and an arrival's 0 -> 1 that later reverts to 0
after a restart becomes a held fall. The plan's P0 fallback ("retune settle, rerun, else ship D2 off") cannot fix an
observability gap; settle is the wrong lever. Fix in plan: P0 must explicitly test (i) parked-car visibility at start
and after a Frigate restart, (ii) whether `active_object_count` > 0 brackets every real departure; add a design
branch for a transient-based departure (moving car seen in the garage between the open and the close-delay, with no
re-rise) if the level model fails. I'd be guessing at Frigate's exact stationary-object semantics; P0 must measure,
not assume.

**HIGH-2 (a glitch fall waives the manual hold-off).** `close_blockers(..., departure=True)` drops a `manual`
hold-off (`security_garage_auto.py:780-785`). For phone D2 the waiver is justified by a person really leaving. For a
count fall it is justified only if the fall is a real car. Repro: operator manually opens Garage A to unload in the
driveway (nobody inside, interior inputs clear), an IR/dusk switch or a shadow drops the count 2 -> 1 for > 90 s,
door opened < 600 s ago -> close at fall+150 s against the person's manual open. Photo-eye covers safety, not intent.
Fix: count-source binding waives the manual hold-off only when corroborated (active count > 0 or a `vehicle_edge`
inside the window before the fall); otherwise it respects the hold-off.

**MEDIUM-1 (timer key / merge under-specified).** The due timers are keyed by person id
(`_depart_due_unsubs[pid]`, `:1227-1233`); a count binding has `person: None`. The plan says "arms the due timer"
with no key. Specify `count:<door>` keys, cancel on door `closed` pop (`:1137` pops only `_depart_pending`, not the
timer; harmless but name it), teardown already clears the dict (`:418-425`). Specify the merge fully: keep earlier
`due`, which `deadline` (max?), which `person`/`source` survives, and the reverse order (count fall after a phone
pending) — the plan only covers phone-after-count.

**MEDIUM-2 (deadline can expire before due).** Count deadline = `opened + 600`; due = fall + settle(90) + close_s(60).
A departure starting > ~450 s after the open (loading the car) pops the binding before it is ever due
(`async_run_departures` `:1243-1245`). Use `deadline = max(opened + BIND, due + retry window)` or state the cutoff as intended.

**MEDIUM-3 (boot / first-value semantics).** "Starts from the current state at setup" — at boot the MQTT count is
`unknown`, and `_opened_at` is re-seeded from the door's `last_changed` (`:361`). Unspecified: is the first numeric
value after `unknown` a level seed or a change? If it is a change, a restart with the door open (inside bind) and a
count that comes back 0 (HIGH-1) produces a fall -> departure close. Pin: first value after unknown/unavailable
re-seeds, never emits; add test `test_boot_first_value_seeds_no_event` and one after `unavailable`.

**MEDIUM-4 (double labelling).** The rise path calls `_note_arrival` + calibrator `note_outcome(..., "entry")` "the
same as `_watch_entry`" (`:2655-2683`), which may already have labelled that auto-open. Require one label per
decision id (dedupe), or the calibrator gets double-weighted entries. Also INV-CC(a) should name the calibrator label
path: a count rise shapes the open model's training, so "no path to open" needs "labels only, deduped".

**MEDIUM-5 (active-count sensor in `garage_vehicle` adds blocker churn).** Appending `sensor_active_object_count` to
the edge blocker makes every moving-object flicker a 20 s `vehicle_edge`. With the proxy's 42-45 % revert rate this
can starve D1/D2 sends (retried, but D2 dies at the deadline). Either keep active count out of the blocker or justify it with P0 (b).

**MEDIUM-6 (§6 config change: census/sighting effects not "unverified" — they exist).** `room_cameras` is read by
`person_sighting.py:367` (F4 sightings bind to the Garage rooms' cameras, rebound on options change,
`presence.py:3914`), by the fused `binary_sensor.<room>_camera_person_detected` (`binary_sensor.py:1594`), and by
`fan_veto.py:372`. So the config change starts F4 garage sightings and feeds room occupancy -> house-state holds. Per
the presence doc's DEAD INPUT HOLDS rule, a dead garage camera holds room occupancy up to
`CAMERA_INPUT_STREAM_DEAD_HOLD_MAX_S` (900 s) and blocks closes via `input_unavailable:` (`:744-747`) — the plan's
(3) is right but should name the 900 s room hold and the ask-to-close spam risk on Frigate restarts. Also state the
dwell change honestly: `res.still.add(eid)` for every camera person leg (`:547-549`) makes a single camera with
occlusion behind a parked car a "still holder", dropping the dwell 20 -> 5 min. SENSOR_FLEET rule 3 is "class by
capability"; a camera holds a still person only in its unoccluded view. Operator decision, not "wanted" by default.

**Enumeration re-run (holds).** `open_cover` emitters: `_fire_open` -> `_issue_garage_command(..., "open_cover")`
(`:2567`) only; `request_close` (`:811`) is the sole close entry. `_depart_pending` writers `:1216`, pops `:1137,
1244, 1250`, clear `:417`. `garage_vehicle` readers: `close_blockers :766`, `_watch_entry :2659`, snapshot `:1746`;
no reader outside the module. Note: Frigate `binary_sensor.*_car_occupancy` is not matched by `_VEHICLE_SUFFIXES`
(`camera_resolver.py:275-279`), so today a Frigate room camera contributes no vehicle leg — the count is the only
car signal (plan correct, worth stating).

**Resolver (holds, conditionally).** Device_id + `platform == frigate` + unique_id segments is integration-declared
keys, no entity-id parsing; zone exclusion rests on the planner's host check that zones are separate devices. Add a
test fixture with a zone count on a different device AND a same-device non-car object count (`_person`).

**LOW-1** INV-CC(b) "sent only when blockers empty at send time" is inherited from `_issue_garage_command`; the test
must drive through `async_run_departures`, not call `close_blockers` directly. **LOW-2** "max across cameras" breaks
the N->N-1 signal if two cameras disagree (one sees 2, one sees 1 and drops to 0): max stays 2. Name it. **LOW-3**
`GARAGE_CAR_COUNT_DEPART_ENABLED` "True if P0 passes" must be a literal at build time; the knob table needs the
trip-wire numbers filled (blank row).

## Framing 2 — goal fidelity

Goal: a free confirmation that a car arrived or left, used if present, and correct for 2-3 car garages when one
leaves and others stay. D1 delivers the arrival confirm and the edge blocker; D2 delivers the multi-car departure —
but only if the source sees parked cars, which the one live data point contradicts (HIGH-1). The fallback silently
ships D2 off, which drops the core of the operator's ask without a design alternative: that is a risk reduction
changing WHAT is delivered. Arrival confirm is limited to URA auto-opens (`GARAGE_OPEN_REVERSAL_WINDOW_S`), so
manual/remote arrivals are not "confirmed" — acceptable for the calibrator, but say so. The §6 dwell 20 -> 5 min and
F4 garage sightings are scope the operator did not ask for; surface as an explicit decision. Non-goals are honest.

## Must-fix in plan
HIGH-1 (P0 scope + alternative departure design), HIGH-2 (corroborated waiver), MEDIUM-1..6.

## Re-review (rev 2, 2026-12-21)

Greps re-run on release-v5.109.3 (7187504be). Live `.storage` mount was down, so the 08:00 doorbell_lite
designation was NOT verified by me.

**Prior findings.** HIGH-1 resolved (moving-car episode; level dropped). MEDIUM-1 resolved (`car:<door>` key,
door-closed cancel, both merge orders). MEDIUM-2 resolved (`deadline = due + 300`; phone `max(edge+600, due+300)` is
byte-identical at defaults). MEDIUM-3 resolved (episode starts only on a live door edge; first value seeds; dropout
re-seeds and clears seen). MEDIUM-4 resolved (`_note_arrival` returns if `arrival_at` set, calibrator `entry` is a flag).
MEDIUM-5 resolved (active only, capped 120 s, named INV-C6 exception). MEDIUM-6 resolved by §6 = No. LOW-1..3 resolved.
HIGH-2: mechanism changed, but see R-HIGH-1.

**R-HIGH-1 (waiver nearly never true on a real departure).** `waive_manual = NOT person_during_seen`, where
person_during_seen = any garage occupancy input `on` between seen and gone. Garage inputs are motion-class (fleet rule:
ZV holds 30-70 s), the driver walked in just before the car moved, and a motion/mmWave sensor also fires on the moving
car itself. So on the main case (driver opens manually, drives out) the waiver is false, the 10 min manual hold-off
(`const.py:4493`) blocks, and the binding dies at `deadline = gone + 60 + 300`, before the hold-off ends
(open + 600 s). Net: the car source closes only non-manual opens or merges with a phone. That drops the operator's
multi-car departure case for the common open path. Fix: corroborate on inputs going `on` AFTER seen and not explained
by the car (e.g. camera person legs of the car camera = 0 during seen, or input on only after gone + X), and make P0 (c)
report the waiver-true rate on real departures as a go gate; or extend the car deadline to cover the hold-off.

**R-MEDIUM-1 (approach subtraction must be device/sibling-aware).** §5a says "MINUS `approach_cameras(door)`". The
Frigate `camera.doorbell_lite` and its Protect channels are different devices; if the designation names a Protect
entity, an entity-id subtraction leaves the Frigate camera, the door stays ambiguous (no signal). Specify subtraction via
`_default_camera_devices` sibling matching (`security_garage_auto.py:330-333`), and test it with the Protect entity designated.

**R-MEDIUM-2 (seam).** §8 says `GARAGE_CAR_ARRIVAL_EDGE_S` replaces the `120` literal in `note_manual_open` (`:2857`),
a line the one-step build owns. Either leave the literal in this build or name it as a planned merge conflict. The
one-step worktree has no commits yet touching `_home_edges` (grep: `:1816, 2856, 2862` unchanged).

**Holds:** episode model, boot baseline, cap, merge, deadline arithmetic, INV-MC enumeration (single `open_cover`
emitter `:2567`; `departure=` only at `:1248`).

**Verdict: FIX** — R-HIGH-1, R-MEDIUM-1, R-MEDIUM-2.
