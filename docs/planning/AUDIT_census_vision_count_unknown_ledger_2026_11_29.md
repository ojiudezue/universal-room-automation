# AUDIT: why the vision (clip) count is not counting in the census, and how to get its history (2026-11-29)

Read-only. Run 2026-11-29 12:44-12:55 CST (`date` = Sun Nov 29 12:44:53 CST 2026). HA recorder and URA DB opened read-only over `ssh ha`. No Bermuda diagnostics, no profiler, no code or HA state changed.
Presence/HVAC STATE_OF_PLAY docs NOT read in full: this is an identity/vision-census question, not a presence-sensor or HVAC change. The identity manual (`docs/Coordinator/IDENTITY_FUSION_CAMERAS_MANUAL.md` s5 F-LEAD lines 380-400) and the census plan were read for the parts cited.
Times CST unless "Z". URA DB timestamps are UTC or carry an offset.

## 0. Answer in brief

1. **No exception.** The brief's premise (that `cv.vision_status(healthy)` or `cv.ledger_state` raised) is not what the code does. `"unknown_ledger"` is the by-design return of `vision_status` when the ledger state is not `known` (`crossing_vision.py:1879-1887`). Both reads are trivial property reads that cannot raise. The census-side `except` that also yields `"unknown_ledger"` (`camera_census.py:6978-6982`) is not needed to explain anything.
2. **The crossing ledger has been `unknown` since the unclean restart on 2026-11-20 20:27.** Its last anchor was 2026-11-20 00:10Z (11-19 18:10 CST). All 262 term rows since 2026-11-21 are `applied=false, reason=unknown`. About 9 days with zero anchors.
3. **Even a known ledger would not move `people_around`.** `CROSSING_VISION_AWARENESS_VISION_LEADS = False` (`const.py:7566`) makes `aware = guest_cam` in every case (`census_deconflict.py:130-143`). So `count_provenance=camera` and a state equal to the camera count is correct and expected today. Two independent reasons the vision count is not visible.
4. **The vision producer itself works.** 235 `ok` clip counts in 8 days (11-22..11-29). It is the aggregation (the ledger) that is dead.
5. **History:** the awareness attributes are deliberately unrecorded (`sensor.py:4283-4285`); the vision-only estimate `guest_vis` is never persisted at house level. Thanksgiving's vision-only house count cannot be reconstructed (no ledger baseline). Per-crossing counts can (section 4).

## 1. PART 1: what the clip-based vision count is FOR

### Operator goals, verbatim (charter: `ARC_DRIFT_ANALYSIS_identity_vision_census_2026_11_13.md:6-40`)
- "Vision is to assist census accuracy. And assist arrivals accuracy and personalization. Especially when combined with facial recognition from the nvr systems. Frankly our job is to make it faster and faster until it can eventually be used in security applications too."
- "make census almost bullet proof at entry... You could even essentially base census entirely on this"
- "guests should be both vision and frigate/protect person counts with deconfliction. Until we trust vision"
- "The hard part about census is NOT residents"
- "Interior vision is meant to supplement person counts sensors." (same file, 2026-11-14 additions)
- Hard constraint: "I need away to be fast acting. That's how it saves $ on energy treatment."
- "vision will eventually be able to pull short clips of video to watch. Make sure no plan precludes that." (clip frame-source path, e.g. llmvision `video_analyzer` on a Frigate clip)

### Reading of the purpose
The arc is staged: **inform -> cross-check -> (earned) lead -> possibly replace**. Today it is a **dark cross-check**. Evidence:
- `PLANNING_crossing_vision.md:67-90`: "This plan produces evidence. Whether and where it acts is the census plan's ladder." Objective = count people per crossing, keep a house crossing ledger L, fuse with egress identity.
- `PLANNING_census_deconfliction.md:68-69`: "`CROSSING_VISION_AWARENESS_VISION_LEADS` (rung 1, default False) decides whether vision may change the awareness VALUE (flip F-LEAD). While False, `aware_guests == guest_cam` in every case, so F2-A equals F2-T plus agreement metadata." The agreement metadata (cases A/B/C/D, `aware_agreement`) is the cross-check.
- The ledger term is a guest-side term: `guest_vis = max(0, L - R)` (`crossing_ledger.py:283-286`), combined with the camera guest count by max/deconflict, residents subtracted once (`R`). It is not a standalone house count and not a per-clip count of the whole house.
- Trust view (F2-T: AWAY, house-state, security, lock, HVAC readers) stays on camera count. Awareness view (F2-A) feeds only the display class today (`PLANNING_census_deconfliction.md` s3.2 ladder; manual line ~386-396).
- Replacement is the long-run aspiration only ("You could even essentially base census entirely on this"), gated behind F-LEAD, then consumer-class promotion (notification, comfort, security) each with its own measured bar.

### The F-LEAD gate (what flips `CROSSING_VISION_AWARENESS_VISION_LEADS` to True) and its status
Gate text, `PLANNING_census_deconfliction.md:74` (rung 0) and bars a-e `:127-139`:
- Bars a, b, d, e plus the s15.7a numbers: at least 100 graded crossings over at least 7 days including at least 10 with a non-resident; exact >= 95% overall and >= 90% at night, per door; vision wins >= 80% of B/C disagreements; false guest <= 2%; healthy >= 95%.
- Bar a (drift): residue 0 on >= 80% of >= 10 independent empty anchors, none |residue| > 1.
- Bar e (known share): ledger `known` >= 90% of time (const `CROSSING_VISION_GO_KNOWN_SHARE_MIN`).
- Direction: every door group needs a P3-D6 verdict FLIP-READY or TRACKER-READY (Wilson LB 0.90); "a door group without a verdict blocks F-LEAD for the house".
- Then an operator Tier-3 checkpoint (CD4, `PLANNING_census_deconfliction.md:308-311`).

Status 2026-11-29: **gate not met on its prerequisites; flip not scheduled.**
- Known share measured 14.7-16.4% over 11-17..11-24 (kanban `due_check_2026_11_24_overnight_FK`, `kanban.data.yaml:36615`); bar e needs 90%. Since 11-20 20:27 it is 0% (this audit, section 2).
- Anchors: 5 in 11-17..11-24, 0 since; bar a needs >= 10.
- Direction bar: tracker 23/36, P3-D6 bar unmet (`AUDIT_identity_arc_gates_2026_11_26.md`, row 6, "OVERDUE, nobody ran it").
- Blocking decisions waiting on the operator: card `CROSSING-LEDGER-RESTART-RESTORE-1` (Tier 3, `waiting_operator`, `kanban.data.yaml:36908`) and the empty-house-anchor doctrine PICK held on `CENSUS-DECONFLICTION-LEDGER-1` (`kanban.data.yaml:35245-35252`, "blocked on operator A/B anchor pick").
- The F-LEAD regression trip-wire exists but is dormant while the flag is False (`crossing_vision.py:2377-2380`).

## 2. PART 2: mechanism

### 2.1 The label is not an exception
- `camera_census.py:6958` initialises `status, ledger_state = "switch_off", "unknown"`. Lines 6976-6982 overwrite them from `cv.vision_status(healthy)` and `cv.ledger_state`.
- `crossing_vision.py:1875-1887`: `ledger_state` returns `self._ledger.state`; `vision_status` returns `switch_off` if disabled, **`unknown_ledger` if `self._ledger.state != STATE_KNOWN`**, `dark` if unhealthy, else `ok`. No call there can raise.
- Ambiguity to rule out: `ledger_state=unknown` is also the census-side default, so the live attributes alone cannot separate "producer says unknown" from "exception". The discriminator is the URA DB (below): the producer itself wrote `reason=unknown` terms as recently as 2026-11-29 18:39Z (12:39 CST). That reason comes only from `crossing_ledger.py:445-446` (`if self.state != STATE_KNOWN ... applied=False, reason="unknown"`; documented in `AUDIT_crossing_ledger_reason_unknown_2026_11_17.md`). The producer is alive, evaluating, and its state is `unknown`.

### 2.2 Why the ledger is unknown: no anchor since 2026-11-20
A ledger becomes `known` only through `_anchor()` (`crossing_ledger.py:516-538`). State is RAM only: every restart returns it to `unknown` (`crossing_ledger.py:239-240`). Anchor predicate (`crossing_ledger.py:471-483`, `evaluate` 485-503), sampled every `CROSSING_VISION_LEDGER_EVAL_S`=60 s (`const.py:3913`), needing 900 s continuous (`const.py:3885`):
- fresh camera body total == 0, and fleet not dark, and **no held Tier-1 room input** (`CROSSING_VISION_LEDGER_ANCHOR_NEEDS_NO_HOLD` True, `const.py:3891`), and no Tier-1 rising edge, and no entry term, and `R` (resident term) not None.
- Held inputs come from `crossing_vision.py:1889-1973` (`_held_inputs`); stuck radars released only if the room fusion excludes them (`CROSSING_VISION_LEDGER_ANCHOR_IGNORES_STUCK`, `const.py:3910`).

Fire check (URA DB `memory_episodes`, `episode_type='crossing_vision_ledger'`, 445 rows total, first 2026-11-14 22:08Z, last 2026-11-29 18:39Z):

| UTC day | anchor | lift | reconcile | term applied=1 | term applied=0 (unknown) |
|---|---|---|---|---|---|
| 11-19 | 3 | | 1 | | 18 |
| 11-20 | 1 | 3 | 3 | 14 | |
| 11-21 | | | | | 16 |
| 11-22 | | | | | 20 |
| 11-23 | | | | | 19 |
| 11-24 | | | | | 38 |
| 11-25 | | | | | 43 |
| 11-26 | | | | | 65 |
| 11-27 | | | | | 31 |
| 11-28 | | | | | 41 |
| 11-29 (to 18:39Z) | | | | | 25 |

Last anchor: 2026-11-20T00:10:24Z. Last lift 2026-11-20T23:25Z (L 2->3). Last applied term 11-20 (matches `AUDIT_identity_arc_gates_2026_11_26.md`: last applied term 11-20 23:26Z). Unclean restart 11-20 20:27 CST (kanban 11-24; recorder_runs show a run ending and run 1267 starting 11-20 22:47). **Zero anchors in the following 9 days.** Restarts since: 11-20 22:47, 11-22 21:47, 11-24 22:37/22:41/22:43/23:27, 11-27 02:41, 11-27 11:46 (recorder_runs; current run 1274 since 2026-11-27 11:46:21 CST, no restart for ~2 days).

Why no anchor, measured from the recorder (one-shot replay, script run on HA, scratch only; `/private/tmp/claude-501/-Users-okosisi-Code-universal-room-automation/b0f1b104-7b3f-48a2-939a-2880b7315b1b/scratchpad/r4.py`):
- Recorder `states` only begins 2026-11-22 04:12 (min `last_updated_ts`), so the replay is valid only from then. (My first pass included 11-21 and falsely showed "clean" runs; those are missing-data artefacts, discarded.)
- Since 11-22 04:12: house `census_snapshots` (frigate+unifi bodies) show 41 zero-body runs of at least 900 s. **Every one has at least 2 Tier-1 inputs `on`/dead/edging inside it** (blockers per run 2 to 53). The long overnight runs (e.g. 11-24 00:18, 480 min, 17 blockers; 11-28 00:11, 488 min, 38 blockers) are residents asleep: bodies read zero (cameras do not see bedrooms) while bed-presence, bedroom mmWave and `jaya_3_presence` correctly hold the anchor. Top repeat blockers over the window: master bedroom mmWave (37 runs), jaya bathroom PIR (37), garage A occupancy (35), two `screek` L13 radars (28/27), Inovelli mmWave (27).
- The most recent 178-min zero-body run (11-29 09:26) still had 8 blockers (garage A opener motion, garage hallway, master bedroom mmWave, garage A occupancy...). Whether those were truly stuck-and-released by the room fusion live is **unknown** (see refutation).

This reproduces the earlier audits (`AUDIT_ledger_anchor_holders_2026_11_19.md`, `AUDIT_crossing_ledger_restart_known_time_2026_11_17.md`): the anchor needs a truly empty, quiet house with no held radar, which a 4-resident, mmWave-dense, restart-prone house rarely gives (and restarts erase what an anchor earns).

### 2.3 Thanksgiving (2026-11-26) fire check
- Census peak (URA DB `census_snapshots`, zone house): 2026-11-26 21:40:12Z (15:40 CST) identified 4, unidentified 11, total 15, frigate_count 17, unifi_count 3. (Brief quoted 17/13 at 15:56 CST; the recorder-side `people_around` state is the camera count, so 17 matches frigate_count; the DB snapshot total is 15. Different tick or field; not reconciled.)
- Ledger on 11-26: 65 term rows, **all `applied=false, reason=unknown`**; no L, so `guest_vis=None`, case D, `aware_agreement=single_source`. The ledger could not have said anything on Thanksgiving.
- Clips were analysed anyway: `crossing_vision_shadow` has 81 rows on 11-26 (CST), of which 39 `ok` with a `people_count`. Door-flow people counts from `ok` clips on 11-26: entries 14 crossings / 24 people, exits 23 / 26, ambiguous 2 / 2. In the ledger term rows (12:00Z 11-26 to 06:00Z 11-27), by source: entry camera 19 rows / 28 people, entry vision 10 / 15, exit camera 20 / 30, exit vision 17 / 20.
- Even with a perfect anchor, door flow nets to about zero or negative over the day against a house of 15, so the vision ledger as built would not have reconstructed the 11 guests; they were mostly inside before the visible crossings or came through unwatched or unanalysed paths. This is an observation about coverage (only 235 `ok` of 378 non-error rows in 8 days), not a fix claim.

### 2.4 Other vision producers (fire check)
`crossing_vision_shadow` rows 11-22..11-29 outcomes: ok 235, clustered 111, no_frigate_event 89, error 19, blank 13. Per-crossing `agreement_case`: D 280, A 93, C 48, B 4, empty 42. Case D dominates because the ledger is unknown (vision missing), so the cross-check has had almost no agreeing/disagreeing sample since 11-20.

### 2.5 One mechanism for all observations
Ledger state `unknown` (no anchor since 2026-11-20: every empty-looking window has a held Tier-1 input or edge, and RAM state is wiped by each restart) -> `census_tick` returns `(None, healthy)` -> `_compute_awareness` case D -> `count_provenance=camera`, `aware_agreement=single_source`, `vision_status=unknown_ledger`, `ledger_state=unknown`. Independently, F-LEAD False would keep provenance `camera` even if known. All 262 `applied=false` terms since 11-21 and the missing Thanksgiving ledger values follow.

### 2.6 What would refute this
- Live attribute `crossing_ledger` on `sensor.ura_security_coordinator_outside_open_tracks_diagnostic` (`sensor.py:4651`, unrecorded at `sensor.py:4736`; the entity is now enabled and recording 19,876 state rows since 11-22 but without that attribute): `state` = `known`, or `unknown_reason`, `held` (holders list), `anchor_zero_suppressed`. If it shows `state=known`, or an empty `held` list with `anchor_zero_suppressed=no_census_tick`, my anchor-blocker story is wrong. I could not read it: the `ssh ha` shell has no `SUPERVISOR_TOKEN` and no HA MCP tool was available to me. Live holders are therefore **unknown**; the replay is circumstantial.
- A new `kind='anchor'` row in `memory_episodes` while the house is verifiably quiet would show anchoring works and my window replay mis-modelled stuck release.
- A `census_awareness` exception in the HA log would show section 2.1 wrong; `journalctl` does not exist on this ssh target, so debug logs were not available. The only handler there logs at DEBUG (`camera_census.py:6992`, `:6951` area). I did not obtain HA logs; the "no exception" conclusion rests on code reading plus the producer's own `reason=unknown` rows.
- Trip-wire: `crossing_ledger_anchor_zero` (`crossing_vision.py:2130`, LOW, once, 172,800 s = 48 h, `const.py:3927`) should have paged; it re-arms at restart (`setup_ts`) and `fire_stuck_signal` dedups. I did not locate its notification rows; whether it fired is unknown.

## 3. PART 3: history

### 3.1 Why the recorder has no awareness attributes
Not a configuration.yaml exclude. The recorder section (`/config/configuration.yaml:12-333`, `purge_keep_days: 7`) lists no `sensor.ura_census_*` entry (checked the list I read; the full list was not exhaustively diffed, see unknown below). The cause is code: `_CensusAwarenessSensor._unrecorded_attributes = {"count_provenance","aware_agreement","vision_status","ledger_state"}` (`sensor.py:4283-4285`, comment "Display metadata, changes per tick: kept out of the recorder"). The recorded attributes are only `state_class`, `icon`, `friendly_name` (recorder `states` for `sensor.ura_census_people_around`, shared_attrs read 12:4x CST). Docs agree: manual line ~386 "recorded states, unrecorded attributes". The state itself is `view.total` (`sensor.py:4348`) which equals the camera count while F-LEAD is off.
Unknown: not every line of the configuration.yaml recorder `exclude` list (`entities` + globs) was checked for a `ura_census` glob; the DB shows the sensor's state IS recorded (states exist), so it is not excluded.

### 3.2 What URA tables already store crossing-vision results (REUSE before NEW)
| Surface | Where | What it holds | Note |
|---|---|---|---|
| `crossing_vision_shadow` episodes | `const.py:3712`; table `memory_episodes` (`database.py:10700` `log_memory_episode`) | per crossing: `outcome`, `people_count`, `frame_counts`, `direction`, `door_group`, `agreement_case` (A/B/C/D), `model`, `latency_s`, `frame_source`, `event_id` | 752 rows, kept at least 15 d (rows back to 11-14). The one per-clip count source. |
| `crossing_vision_ledger` episodes | `const.py:3877` | term/anchor/lift/reconcile events with `n`, `term_source` (vision/camera), `l_before`, `l_after`, `applied` | 445 rows. `l_after` null while unknown. Reconstructs L only across known stretches. |
| `census_snapshots` | `database.py:1065` | camera house census (`identified_count`, `unidentified_count`, `total_persons`, `frigate_count`, `unifi_count`), ~90 s | The camera side of any comparison already persists. |
| `egress_identity_outcome` | `const.py:3688` | identity attach per crossing | F3, not a count. |

Not stored anywhere: house-level `guest_vis`, `aware_guests` vs `guest_cam` pairs, `aware_agreement` over time. (`guest_vis` is computed in RAM at `crossing_ledger.py:283` and consumed only in the same tick, `camera_census.py:6984-6992`.)

### 3.3 Can Thanksgiving's vision count be reconstructed?
- House-level vision estimate: **No.** The ledger was unknown (no baseline L, no `l_after`), so no table holds `guest_vis`; anchors were last logged 11-20.
- Per-crossing vision counts: **Yes**, from `crossing_vision_shadow` (11-26: 81 rows, 39 `ok`), and per-term people counts from `crossing_vision_ledger` (65 terms). A replay "L = 0 at midnight plus entries minus exits" is meaningless (net about -2), so I did not present it as a house count.

### 3.4 Smallest way to get a durable vision-vs-camera series (recommendation)
**Option A (recommended, smallest):** one new row-per-change write of the existing house-level deconfliction output into the REUSED `memory_episodes` table (the `crossing_vision_ledger` path or a sibling type), written from `_compute_awareness` (`camera_census.py:6955-7005`) only when `(guest_cam, guest_vis, ledger_state, aware_agreement)` changes, with a zero-fire trip-wire per CLAUDE.md. It adds no entity, no recorder load, retains with the same lifecycle as the other crossing rows, and is joinable to `census_snapshots` by timestamp. Cost: one DB write path (shared-primitive adjacent: read-only on the census value, new writer on `memory_episodes`; Tier 2).
**Option B:** expose `guest_vis` (and `ledger_state`) as a recorded numeric sensor (e.g. a `sensor.ura_census_vision_guests` with `state_class=measurement`, state `unknown` when ledger unknown). Gives HA history and graph UI for free, but a new entity on the Whole House device (device-tree rules, `DEVICE_TREE.md`) and recorder rows every tick unless throttled.
**Option C (zero code):** remove `vision_status`/`ledger_state` from `_unrecorded_attributes`. Rejected as the series: the values are strings, and `guest_vis` is not an attribute at all, so it would not answer "vision count vs camera count".

Marginal-benefit note: all three are only useful once the ledger is `known` (`guest_vis` is None otherwise, so every row would read "missing"). Until anchors happen, a series records only "unknown". The first fix is the ledger availability (section 5), not the history writer.

## 4. Falsification summary
- "Not an exception": would be refuted by a DEBUG `census awareness compute failed` or `crossing ledger census_tick failed` trace, or by `ledger_state` reading `unknown` while the producer's term rows read `applied=true`. Neither seen: 25 term rows today (11-29, to 18:39Z) are all `reason=unknown`.
- "No anchor because Tier-1 inputs are held": would be refuted by the live `held` list being empty during a 15+ min empty window with bodies 0 and `R` not None.
- "F-LEAD False explains `camera` provenance": confirmed by `const.py:7566` and `census_deconflict.py:130-143`.

## 5. What a fix would touch (not done; for the operator)
1. **Ledger availability (the real gap):** `CROSSING-LEDGER-RESTART-RESTORE-1` (Tier 3: persist L + guarded boot restore, `crossing_ledger.py`, `crossing_vision.py` setup/teardown) and/or the anchor-doctrine PICK on `CENSUS-DECONFLICTION-LEDGER-1` (`CROSSING_VISION_LEDGER_ANCHOR_NEEDS_NO_HOLD` at `const.py:3891`, `_held_inputs` at `crossing_vision.py:1889-1973`). Config-first check: the knob `CROSSING_VISION_LEDGER_ANCHOR_NEEDS_NO_HOLD` is a rung-1 module constant, not a live knob.
2. **Make the live holder list visible without REST:** move `crossing_ledger` out of `_unrecorded_attributes` (`sensor.py:4736`) or log holders on page (the anchor-zero page text already names them, `crossing_vision.py:2130-2157`).
3. **History:** Option A above (`camera_census.py:6955-7005` + `database.py`/`memory_episodes` write helper + trip-wire).
4. **F-LEAD:** no change until bars a, b, d, e and the direction verdicts are measured; `const.py:7566` stays False. The scorer (P2-D6) and the Row-6 direction score are overdue (`AUDIT_identity_arc_gates_2026_11_26.md`).
5. **Restart discipline:** 8 restarts in 9 days (recorder_runs), 5 at night; each erases a known ledger. Current run since 11-27 11:46 has been quiet and still produced no anchor, so restarts are not the only cause.

## 6. Unknowns
- Live `crossing_ledger.held` and `state`/`unknown_reason` (no token, no HA MCP tool).
- Whether the `crossing_ledger_anchor_zero` NM page fired.
- Whether the full configuration.yaml recorder excludes list contains any `ura_census` glob (state rows prove the state is recorded).
- Gap between the brief's "17 people / 13 guests at 15:56 CST" and the DB snapshot's 15 total / 11 unidentified at 15:40 CST.
- Live stuck-exclusion decisions (RAM only) for the held radars.
