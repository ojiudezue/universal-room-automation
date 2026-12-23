# ecobee zone preset match: select Home/Sleep/Away when the thermostat carries the zone's numbers (WIGTON-ECOBEE-ZONE-PRESET-MATCH-1)

Status: PLAN, not reviewed, not built. Card WIGTON-ECOBEE-ZONE-PRESET-MATCH-1 (approved by the operator 2026-12-23).
Related: WIGTON-ECOBEE-PRESET-DRIVEN-1 (config step, waiting on Omonele), DPM-PER-ZONE-HEAT-1 (per-zone ranges, shipped
in the v5.109.x line; Wigton runs v5.109.13). Planner: ura-planner.

I read `docs/Coordinator/HVAC_ARCHITECTURE_STATE_OF_PLAY.md` completely before writing anything (header entries through
2026-12-22, §1-§9e, the §10 ledger C1-C41, §11, §12) and `docs/planning/PLANNING_ecobee_hold_and_per_zone_heat.md`
completely. I re-assert no §10 claim. This plan stands on C40 (a comfort select holds the DEVICE's numbers) and C41
(the select can name a comfort outside heat_cool; n=1, not built on). It adds one fact to the C41 family (§2, F3) that
the build must record in §5b.

Paths: `hvac*.py` are under `custom_components/universal_room_automation/domain_coordinators/`.

## Operator words (binding, verbatim)

- 2026-12-23: "Ok you know I like to be preset driven so changing the preset drives the temp."
- 2026-12-23: "I thought each thermostat could gets its own numbers and we can get as close to her stuff as possible vs
  one set of house numbers."
- 2026-12-23 (approved change): "URA treats each zone's own numbers as 'what that thermostat's Home/Sleep/Away should
  be', selects the mode, and flags it if the thermostat drifts from them. That removes the offset. It stays inside the
  shared HVAC logic, with the ecobee layer just sending the commands."
- 2026-12-23 (guard): "for any new hvac code Make sure as much brand logic separation is kept abstracted as possible,
  maintaining our split." Memory `feedback_thermostat_brand_layer_is_thin_command_adapter`: the adapter only commands,
  reads and classifies per brand.

---

## 0. Bottom line

1. **What changes.** Today `_branch_for` rung 2 (`hvac_strategy.py:1454-1458`) holds a RANGE whenever the zone has its
   own pair for the preset, whatever the hold style. Under hold style `select` only, rung 2 becomes a question the
   shared HVAC coordinator answers: "has this thermostat shown that its own comfort setting for P equals the zone's
   pair?" Yes, or not yet checked: select the comfort (preset-driven). Checked and different, or the check could not
   complete: hold the zone's range (today's behaviour) and flag the thermostat.
2. **How URA learns the device's numbers: it already does.** After a select, the existing option-C settle
   (`preset_of` → `_settle_candidate`, `hvac_strategy.py:1510-1519`) snapshots the heat_cool legs at the end of the 180 s
   echo window into `Held.settled`. Measured live at Wigton 12-21 (§2): HomeKit reports the comfort legs within 0-2 s of
   the select, as whole degrees. The plan adds one READ verb that hands `settled` to the shared layer. No new probe, no
   learned table.
3. **Brand split.** The adapter gains one read (`device_comfort`) and reads one new context answer in `_branch_for`.
   The match rule, tolerance use, mismatch latch, recheck, Repair, NM and display all live in `hvac.py`. Carrier and
   Generic: byte-identical (the read returns None; they never reach `_branch_for`).
4. **Kill switch exists already:** hold style `range` (the default) leaves rung 2 exactly as today. The new path is
   reachable only when an operator sets a thermostat to `select`.
5. **Tier 2-DB** (3 framing-disjoint reviews + framing G + live validation), elevated by the standing regression-prone
   rule for HVAC precedence. §11 explains why not Tier 3.
6. **Config change this implies (operator decision O3):** keep the per-zone values on ALL Wigton zones (they are live
   today, §2 F4). The PRESET-DRIVEN-1 card's step "clear the per-zone ranges on Upstairs/Downstairs" is no longer
   needed: those values become the thing URA checks the thermostat against.

---

## 1. Institutional context verified

### 1a. Config-first check (step 1b of the build gate)
Is there a setting that gives a preset-driven Master Suite with no offset? No.
- Hold style `select` with the per-zone pair set: rung 2 forces a range (code, `hvac_strategy.py:1457`).
- Hold style `select` with the per-zone pair CLEARED (the PRESET-DRIVEN-1 route): URA selects, but the zone baseline
  falls back to the house Seasonal Baseline, one set for all three thermostats. The arrester reference is the device's
  `settled` legs, and the zone status `comfort_ranges` shows the house numbers. Master Suite's numbers differ from
  Upstairs/Downstairs (Home 70/73 vs 71/74), so one house set cannot describe both: that is the 1 °F display offset
  the card names.
- House baseline set to Master Suite's numbers: moves the offset to Upstairs/Downstairs.
Code is needed. Config does the rest (O3, §9 order).

### 1b. Docs read
| Doc | How | Relevance |
|---|---|---|
| `docs/Coordinator/HVAC_ARCHITECTURE_STATE_OF_PLAY.md` | complete | header DPM-PER-ZONE-HEAT-1 Build 1/2 entries, §4.1 adapter row, §5b, §9e gates, §10 C40/C41 |
| `docs/planning/PLANNING_ecobee_hold_and_per_zone_heat.md` | complete | rung ladder §3.1, parked option B "select, read back, upgrade" (§3.1 table), INV-EH/ZB/AR, D3 trip-wire |
| `docs/planning/PLANNING_hvac_w1c_p2_ecobee.md` | REV 4 / 4.1 sections via the two docs above | option C settle rules (C.5, C.6), R1-R4 |
| Kanban cards WIGTON-ECOBEE-PRESET-DRIVEN-1, WIGTON-ECOBEE-ZONE-PRESET-MATCH-1 (`docs/planning/kanban.data.yaml:72-73`) | full | operator words, facts 2026-12-23 |

### 1c. Code read (`develop` @ `13f2ed224`)
| Code | What it does today |
|---|---|
| `hvac_strategy.py:1057-1078` `AdapterContext` | fields incl. `hold_style`, `zone_baseline(entity, preset, zone_only=)` |
| `hvac_strategy.py:1117-1157` `_ctx_hold_style`, `_ctx_zone_baseline`, `_ctx_zone_pair` | context reads, never raise |
| `hvac_strategy.py:1212-1255` `Held` | `label`, `mode`, `lo`, `hi`, `t_issued_wall`, `settled` (heat, cool); persisted in `__w1c_adapter` |
| `hvac_strategy.py:1437-1480` `_branch_for` | freeze → R; **rung 2 own pair → R**; stored composition → R; style `range` → R; vacation rung; unmapped → R; no select → R; else S |
| `hvac_strategy.py:1483-1561` `preset_of` | select hold: label inside 180 s; then lazy settle from the window-end state; legs within tolerance of `settled` → label, else `manual` |
| `hvac_strategy.py:1576-1606` `_settle_candidate` | settles only from the state as of the window end (B-M1 / D-M1) |
| `hvac_strategy.py:1675-1727` `hold_needs_reassert` | R1 branch ≠ `held.mode`; R2 not selected this boot; R3 legs left the range; R4 URA-looking settled deviation |
| `hvac_strategy.py:1729-1764` `reference_setpoints` | settled select → `settled`; unsettled select → zone baseline |
| `hvac_strategy.py:1766-1806` `note_hold_mismatch` | D3 trip-wire: counts `preset_of != target` |
| `hvac_strategy.py:2025`, `:2103`, `:2236`, `:1696` | the four callers of `_branch_for`: `hold_preset`, `pin_preset`, `set_preset_range`, `hold_needs_reassert` |
| `hvac.py:7691-7707` `_w1c_hold_style` | zone's style, default `range` |
| `hvac.py:7712-7769` `zone_baseline`, `_w1c_zone_baseline`, `zone_own_pair` | the zone pair (cool, heat), raw config values, conflict-aware |
| `hvac.py:7771-7797` `zone_comfort_ranges` | display attr builder |
| `hvac.py:7799-7887` `_check_zone_comfort_repairs` | level-triggered shared Repairs with CM-reload adoption by prefix |
| `hvac.py:7889-7952` `_note_hold_mismatch` | S1 per-zone call (`hvac.py:3716`), NM once per thermostat per local day via `_s10_notify` |
| `hvac.py:437` `set_adapter_context(...)` | where context callbacks are wired |

### 1d. Prior-art scan: REUSE or BUILD, per piece
Greps 2026-12-23 over `const.py`, `hvac_const.py`, `config_flow.py`, `options_flow.py`, the entity platforms,
`domain_coordinators/*.py` and `docs/planning/*`:
- `comfort_match|device_comfort|COMFORT_RECHECK|comfort_mismatch` → **no hits** anywhere in the integration.
- `_branch_for(` → the definition plus 4 callers (listed above).
- `settled` → only the option-C select-hold machinery in `hvac_strategy.py`.

| Piece | Verdict | Where / why |
|---|---|---|
| Learning the device's comfort numbers after a select | **REUSE** `Held.settled` + `_settle_candidate` | `hvac_strategy.py:1510-1519`, `:1576-1606`. Window-end rule already excludes a person's change after the window |
| Handing those numbers to shared code | **BUILD** adapter read verb `device_comfort(hass, entity_id, preset) -> (cool, heat) \| None` | Base (`GenericStrategy`) returns None, so Carrier/Generic inherit None. A read, not a decision |
| Match rule | **BUILD** in `hvac.py` `_comfort_verdict_for(...)`; **REUSE** tolerance `strategy.echo_tolerance_f()` (ecobee 0.5 °F, `ECOBEE_RANGE_TOLERANCE_F`) | no new tolerance knob |
| What the device should carry | **REUSE** `zone_own_pair` (`hvac.py:7755`) | raw config pair, never `wire_range`d (see §3.2) |
| Branch decision input | **BUILD** one context field `AdapterContext.comfort_select_ok(entity, preset) -> bool \| None`, read only at rung 2 under style `select` | same pattern as `hold_style` (Build 1) |
| Re-selecting after a recheck | **REUSE** `hold_needs_reassert` R1 (branch R vs held select, and back) | no new write path |
| Flag | **REUSE** `_check_zone_comfort_repairs` (shared, level-triggered, reload adoption by prefix) + **REUSE** the `_note_hold_mismatch` NM-per-day pattern | new Repair key only |
| Display | **EXTEND** `zone_comfort_ranges` attr builder with a per-preset `device` block | `hvac.py:7771` |
| Persistence | **NONE** — verdicts are RAM; a restart re-checks through R2 (one re-select per zone per boot already happens) | §3.4 |
| Range fallback | **REUSE** Branch R unchanged | `hold_preset` / `pin_preset` range paths |
| Option B "select, read back, upgrade" (parked in the parent plan §3.1, revival trigger "operator wants the comfort name") | **REVIVED in narrowed form** | trigger fired: the operator wants preset-driven. Narrowed: only under style `select` with a zone pair; the read-back is the existing settle, not a new timed seam |

### 1e. Memory bodies pulled
`feedback_thermostat_brand_layer_is_thin_command_adapter`, `feedback_config_first_before_code`,
`feedback_marginal_benefit_pushback`, `feedback_extend_existing_never_rebuild`, `feedback_fire_check_and_forward_trace`,
`feedback_coincidental_equality_masks_concept_split` (the C40 root cause), `feedback_no_restart_during_sleep`.

---

## 2. Evidence (measured 2026-12-23, read-only, Wigton recorder via `ssh wigton` + `sqlite3 -readonly`)

**F1. HomeKit reports the device comfort legs right after a select.** The 12-21 window C40 describes (CST):

| Time | Entity | Mode | low / high |
|---|---|---|---|
| 18:54:51 | `climate.master_closet_ecobee_downstairs` | heat_cool | 72 / 77 |
| 18:54:51 | `climate.game_room_ecobee_upstairs` | heat_cool | 70 / 75 |
| 18:54:51 | `climate.study_hallway_ecobee_master_suite` | heat_cool | 63 / 71 (transient) |
| 18:54:53 | `climate.study_hallway_ecobee_master_suite` | heat_cool | 70 / 75 |
| 18:55:34 - 19:01:01 | Upstairs, Master Suite | heat_cool | 70 / 75 (repeated, stable) |

So the legs land within 0-2 s, one unit passes through a transient pair first, and the values are whole degrees (no
Celsius conversion artifacts in this window). The 180 s window-end settle reads the stable pair. Answer to the card's
first question: **yes, HomeKit reports `target_temp_low/high` after a select, and URA already captures them.**

**F2. The match is therefore a compare of `settled` against the zone pair**, both whole degrees, within the adapter's
own 0.5 °F echo tolerance. No rounding rule beyond what `settled` already is. If a unit ever reports fractional legs
(HomeKit stores °C), a 0.5 °F tolerance absorbs a 0.1 °C step (0.18 °F).

**F3. The Current Mode select state is not a usable readback (new fact for §5b, extends C41).**
`select.master_closet_ecobee_downstairs_current_mode` read `unknown` at every recorded change from 12-19 through 12-22
16:05, including after URA's 18:54:51 select that moved Downstairs' legs to its comfort (72/77).
`select.study_hallway_ecobee_master_suite_current_mode` read `home` from 12-21 18:55 through 12-22 16:05 while URA held
RANGES on 12-22 (Build 1/2). The select is a write target only; this plan never reads it. The Downstairs `unknown` is
therefore not a blocker: verification uses the climate legs.

**F4. Live Wigton config (`.storage/core.config_entries`, URA v5.109.13):** all four ZM zones carry per-zone pairs equal
to Omonele's requested numbers, hold style `range`, min gap 3:

| ZM zone | Thermostat | Home heat/cool | Sleep | Away |
|---|---|---|---|---|
| Back hallway, Entertainment Zone | Downstairs | 71/74 | 70/73 | 68/78 |
| Upstairs Zone | Upstairs | 71/74 | 70/73 | 68/78 |
| Master Suite | Master Suite | 70/73 | 69/73 | 67/77 |

No Vacation pair. CM `hvac_s10_rollout_zone_ids` = `zone_0, zone_1, zone_2`. Latest legs 12-23 02:47: Downstairs and
Upstairs 70/73 (their Sleep pair), Master Suite 67/77 (its Away pair): URA is range-holding the zone numbers today.

**F5. The units run their own schedule.** Upstairs' select stepped `home` 06:30 → `unknown` 08:30 → `sleep` 23:30 on most
days 12-12 to 12-21. Under a select hold with Hold Action "until next activity", a schedule step would end URA's hold.
This is the existing Repair `thermostat_hold_action_not_set` territory (ruling 2026-10-06 a) and parent-plan D-MEDIUM-2.
It matters more under select (§3.5, O4).

---

## 3. Design

### 3.1 The rung (adapter side, `_branch_for`)
Ladder after this change, top to bottom:
1. freeze → R (unchanged)
2. **own zone pair for (zone(E), P):**
   - style `range` (or unwired context) → R (**unchanged**, byte-identical)
   - style `select` → ask `_ctx_comfort_select_ok(E, P)`: True → continue to rung 5's option-C ladder (vacation rung,
     mapping, select entity); False or None → R
3. stored S10 composition → R (unchanged; under style `select` a stored composition is checked BEFORE the rung-2 answer
   is acted on, see the note below)
4. style `range` → R (unchanged)
5. option-C ladder (unchanged)

Ordering note (build trap): under style `select`, a stored S10/DPM composition must still force R, because the device
cannot carry DPM numbers. So in code, rung 2 under `select` with True must fall through to rung 3, not jump to rung 5.
Simplest correct form: rung 2 returns R only when (style is `range`) or (the answer is not True); otherwise it does
nothing and the ladder continues at rung 3. Test `test_stored_composition_beats_match_under_select`.

`_ctx_comfort_select_ok` follows `_ctx_hold_style`: unwired → None; raises → None. None → R (safe direction: today's
behaviour).

### 3.2 The match rule (shared side, `hvac.py`)
For thermostat E of HVAC zone Z and comfort preset P (P in home/sleep/away; `wake` reads as home via
`ECOBEE_SELECT_OPTION_FOR`; vacation only via the existing vacation rung, which selects `away`):
- `want = zone_own_pair(Z, P)` as (cool, heat), the RAW configured pair. Never `wire_range` it: `wire_range` widens to
  the min gap, while the device's own comfort is bounded by its own Min Delta. Comparing widened numbers would report a
  false mismatch whenever the zone gap is below the configured min gap.
- `got = strategy.device_comfort(hass, E, P)` as (cool, heat), or None.
- Verdict, per (E, P):
  - **unchecked**: no `got` yet (never selected this boot, or inside the 180 s window). `comfort_select_ok` → True.
  - **match**: both legs within `strategy.echo_tolerance_f()`. → True. Clears the Repair for (E, P).
  - **mismatch**: either leg outside. → False until the recheck time. Raises the Repair, one NM per thermostat per day.
  - **unverifiable**: a select hold of P has been in place longer than `ECOBEE_COMFORT_VERIFY_DEADLINE_S` and
    `device_comfort` still returns None (for example the mode never reached heat_cool, or the settle refused every
    state). → False until the recheck time. No Repair (nothing proven wrong); one INFO; shown in the display.
- **Recheck:** a mismatch or unverifiable verdict expires after `ECOBEE_COMFORT_RECHECK_S`, or at once when Z's own pair
  for P changes (`refresh_preset_ranges` reports the zone), or at restart (RAM). Expiry returns the verdict to
  unchecked, so `_branch_for` answers S again and `hold_needs_reassert` R1 re-selects on the next S1 tick where P is
  the target. Cost while a unit stays wrong: one select plus one range write per (E, P) per recheck period, and up to
  one settle window plus one tick on the device's numbers.
- **Where it runs:** `HVACCoordinator._note_comfort_match(zone_id, zone)`, called in the S1 per-zone pass on FULL ticks,
  immediately BEFORE `_note_hold_mismatch` (`hvac.py:3716`), which is itself before "Determine if preset change is
  needed". The settle has already happened in this pass (R1 hub `update_zone_climate_state` reads `preset_of`). So a
  mismatch found on tick N turns into a range hold on the same tick N through R1. Fast runs read verdicts, never write
  them.
- What it inspects: the held label, not S1's target. `device_comfort` returns only the settled numbers of a select
  hold whose label is P, so the verdict is always about the comfort the unit actually ran.

### 3.3 The adapter read verb
`Strategy.device_comfort(hass, entity_id, preset) -> tuple[float, float] | None`:
- Base / Carrier / Generic: None.
- ecobee: `held = self._held.get(entity_id)`; return `(held.settled[1], held.settled[0])` (cool, heat) when
  `held.mode == HELD_SELECT`, `held.label` maps to the same select option as `preset`, and `settled` is not None; else
  None. Pure read: no settle, no state change. (It must not call `_reference_held`; that hides select holds under style
  `range`, and this verb is only consulted under `select` anyway.)
- Plus one read for the deadline: `select_hold_age_s(entity_id, preset) -> float | None` (seconds since `t_issued_wall`
  of a select hold of P, else None). Base: None. Or fold it into `device_comfort` as a small result object; builder's
  choice, but it stays a read.

### 3.4 What is persisted
Nothing new. Verdicts and recheck times are RAM. After a restart every zone re-selects once anyway (R2,
`_last_sent_select` is per boot), and that select is the re-check. `Held.settled` is already persisted; the verdict is
NOT re-derived from a persisted `settled` at boot, because the device may have been edited while HA was down.
Consequence: a unit that stays wrong costs one extra select + range per restart. Accepted.

### 3.5 Drift: what "flags it" means
Two different things can drift; the plan treats them differently on purpose.
1. **The unit's comfort setting differs from the zone's numbers** (Omonele edits Home in the app, or never set it). Seen
   at the next select's settle. Action: range fallback (O1) + Repair `thermostat_comfort_mismatch_<entity>_<preset>`
   (placeholders: thermostat, preset, the unit's heat/cool, the zone's heat/cool, and the fix: "set <preset> in the
   ecobee app to heat X, cool Y, or change the zone's numbers") + one HIGH NM per thermostat per local day + display.
   Cleared when a later check matches.
2. **The legs move away from `settled` during a select hold** (wall change, schedule step, app edit mid-hold). This is
   the existing path: `preset_of` reads `manual`, the arrester books it against `settled` (== the zone pair when
   matched). It is NOT a comfort mismatch: the plan does not compare continuously, only at settle, so a person or a
   schedule step never raises the comfort Repair. A comfort edit made mid-hold is caught at the next select.

**Fire check for the new producer.** The verdict is a new producer with zero history. Its trip-wires:
- the Repair and NM above (a real mismatch fires them);
- the `unverifiable` verdict (a select that never yields numbers is shown and counted, not silent);
- display attr `comfort_checks` per preset with `verdict`, `device`, `zone`, `checked_at`, plus a per-zone
  `comfort_checks_today` counter. A select-style zone with an own pair that shows `checks_today = 0` across a day with
  preset changes is a visible zero-fire. The existing D3 trip-wire still covers "the unit is not holding what URA thinks
  it holds".
- Forward trace: verdict → `comfort_select_ok` → `_branch_for` → `hold_preset` / `pin_preset` / `set_preset_range` /
  `hold_needs_reassert` → `emit_select_comfort` or `emit_set_temperature` → device legs → `held` →
  `reference_setpoints` → arrester delta.

### 3.6 Interactions (each answered)
| Surface | Effect |
|---|---|
| S10 / DPM stored composition | Rung 3 still forces R under `select` (§3.1 ordering). With DPM off at Wigton, `_s10_desired` = zone pair, and `set_preset_range` deletes a stored range equal to `_baseline_wire` (`hvac_strategy.py:2049-2050` area), so nothing is stored and selection proceeds. Whether DPM is enabled at Wigton: no `dynamic_preset*enabled` key in the entries (read 12-23); either way rung 3 covers it. `preset_range_original` / `set_preset_range` read `_branch_for` (caller `:2236`); a select branch there means S10 has nothing to write on a matched preset (as today under option C) |
| Borrows (nudge, banking, pre-arrival, egress) and their returns | Returns pin through `pin_preset` → `_branch_for` → select when matched/unchecked; a return select starts a fresh settle (a re-check for free). No borrow code changes (§9e operator constraint) |
| Arrester reference (`_arrester_reference` → `zone_baseline` → `reference_setpoints`) | Matched settled select: `settled` == zone pair ± 0.5 °F. Unsettled select: zone pair (`hvac_strategy.py:1757-1762`). Mismatch → range hold of the zone pair. So the reference is the zone pair in every case except the unchecked window, where it is the zone pair by construction. INV-AR below |
| Startup audit | Rehydrated `held` (select, settled) is a reference as today. No verdicts at boot → unchecked → select allowed; R2 re-selects; the re-select settles and checks. An audit in the gap measures against `settled` of the last boot (today's behaviour under option C) |
| §9e gates | Unchanged. A gated zone is not re-selected, so its verdict ages; the check runs at the next select |
| D3 trip-wire (`thermostat_not_holding`) | Unchanged. A matched or mismatched-settled select reads its label, so D3 stays quiet; the new verdict covers the mismatch D3 cannot see |
| Hold Action / unit schedule (F5) | Under `select`, a schedule step with Hold Action "until next activity" ends URA's hold; `preset_of` reads `manual` and the arrester books it (parent plan D-MEDIUM-2 blind spot, unchanged). Same hazard exists under `range`. O4 |
| Carrier | Never constructs `_branch_for`; `device_comfort` None; `_note_comfort_match` returns at once for an adapter whose `device_comfort` is None for every preset (no attr, no Repair, no NM). 168 goldens untouched |
| Generic | Same as Carrier |
| Sibling zones on one thermostat (Downstairs) | `zone_own_pair` is conflict-aware; a conflicting preset has no own pair → rung 2 not reached → style `select` → option C on the device's numbers (today's behaviour). Verdicts are keyed by thermostat, not ZM zone |
| Vacation | No Vacation pair at Wigton → the vacation rung compares effective(vacation) (house) to effective(away) (zone) → unequal → R with house numbers (today's behaviour). With a vacation pair equal to the away pair the rung selects `away` and the check compares the away settle with the vacation pair (identical by the rung's own condition) |
| Freeze | Rung 1, unchanged |
| Downstairs select reads `unknown` (F3) | Irrelevant: the select is written, never read |

---

## 4. Producer and consumer checks

**Value A: the comfort verdict per (thermostat, preset).**
- Producer: `_note_comfort_match` from `device_comfort` (adapter read of `Held.settled`) and `zone_own_pair` (config).
  Dependency health: `settled` capture is live code since v5.103.41, and F1 shows the legs arrive whole and stable
  within 2 s; zone pairs are live config (F4). External ground truth: the unit's legs in the recorder.
- Fire check: zero history (new). Trip-wires §3.5.
- Consumers: `_ctx_comfort_select_ok` in `_branch_for` rung 2 (trust: picks the write verb), the Repair evaluator
  (trust: operator page), `zone_comfort_ranges` display (display).

**Value B: `Held.settled` (existing).**
- Producer: `preset_of` lazy settle. Fired 12-21 on Upstairs and Master Suite (C40 live read: `preset_of` read `home`
  from settled legs). Consumers today: `preset_of` deviation, `reference_setpoints`, R4. New consumer: `device_comfort`
  (read only).

**Value C: the ecobee branch (existing).** Consumers: the four `_branch_for` callers (`hvac_strategy.py:1696`, `:2025`,
`:2103`, `:2236`). Fire check 12-21: Branch S 3 fires, Branch R 0 (parent plan §4.1); 12-22/23 under Build 1-2: Branch R
on all three (F4 legs).

---

## 5. Emission / decision-site enumeration (a hypothesis; the plan review re-runs it)

| Site | Change |
|---|---|
| E1 `hvac_strategy._branch_for` rung 2 | style-aware, reads `_ctx_comfort_select_ok` (§3.1) |
| E2 `AdapterContext` + `set_adapter_context` + teardown | new optional field `comfort_select_ok` |
| E3 `hvac_strategy` new `_ctx_comfort_select_ok(entity, preset)` | never raises, None when unwired |
| E4 `Strategy.device_comfort` (+ deadline read) | base None; ecobee read of `held` |
| E5 `hvac.py` `set_adapter_context(...)` (`:437`) | `comfort_select_ok=self._w1c_comfort_select_ok` |
| E6 `hvac.py` new `_w1c_comfort_select_ok(entity, preset)` | verdict lookup (unchecked/match → True; mismatch/unverifiable unexpired → False) |
| E7 `hvac.py` new `_note_comfort_match(zone_id, zone)` + call in S1 per-zone pass before `_note_hold_mismatch` (`:3716`) | producer |
| E8 `hvac.py` `_check_zone_comfort_repairs` | new Repair key + prefix in the adoption list |
| E9 `hvac.py` `zone_comfort_ranges` | `device` block per preset + `comfort_checks_today` |
| E10 `hvac_zones.refresh_preset_ranges` consumer | changed-pair zones expire their verdicts (it already returns the changed list) |
| E11 `hvac_const.py` | `ECOBEE_COMFORT_RECHECK_S`, `ECOBEE_COMFORT_VERIFY_DEADLINE_S`, `THERMOSTAT_COMFORT_MISMATCH_REPAIR` |
| E12 `strings.json` + `translations/en.json` | `issues.thermostat_comfort_mismatch.{title,description}`; hold-style selector description updated ("Use the thermostat's comfort settings: URA selects Home/Sleep/Away and checks the thermostat carries this zone's numbers; if not, it holds the zone's numbers and raises a Repair") |

Untouched on purpose: `preset_of`, `_settle_candidate`, `hold_needs_reassert`, `reference_setpoints`, the five funnels,
borrow code, B1, the §9e gates, Carrier/Generic strategies (except inheriting the base read).

Lint (extend `quality/tests/test_hvac_zone_baseline_lint.py` or a new one): `_CTX.comfort_select_ok` is read only by
`_ctx_comfort_select_ok`; `device_comfort` is called only by `hvac.py` `_note_comfort_match` and tests.

---

## 6. Falsifiable invariants

Notation: E ecobee thermostat of HVAC zone Z, style `select`, P a comfort preset with own pair `zp(Z, P)` = (cool, heat).
`dev(E, P)` = the unit's comfort setting for P (ground truth: the legs it reports right after selecting P).

**INV-PM (the one the cycle must guarantee).** Under the INV-EH preconditions of the parent plan (§6 there: enabled,
not observing, readable, heat_cool, no freeze, no egress pause, no §9e gate, S1 reaches the decision), at the end of
the second full S1 tick after the start of URA's hold of P, E's legs equal `zp(Z, P)` within 0.5 °F, whatever
`dev(E, P)` is. If `dev(E, P)` equals `zp(Z, P)` within 0.5 °F, that hold is a select (one `select.select_option`
row, zero `set_temperature` rows for P). Broken by any reachable path that leaves the unit on numbers that differ from
the zone pair for longer than one settle window plus one full tick (for example: a verdict never computed because the
call sits after a `continue`; a stored composition skipped under `select`; a mismatch latch keyed by S1 target instead
of the held label; a pin site that reaches select while the latch says mismatch; a recheck that re-selects under a
§9e gate).

**INV-PM-C (Carrier/Generic and style `range`: byte-identical).** No change in any write, ledger row, Repair or
attribute for a Carrier or Generic zone, or for an ecobee zone with style `range`. Pinned by the 168 W1-C P1 goldens,
the option-C suite, the Build 1/2 suites, with no test or fake edited (except fakes that build `AdapterContext`
positionally, if any; the field defaults to None).

**INV-AR-PM.** On E under style `select` with an own pair for P, `reference_setpoints(E, P)` is within 0.5 °F of
`zp(Z, P)` on every tick: unsettled select → `zp` by code; settled matched select → `settled` ≈ `zp`; mismatch → a range
hold of `wire_range(zp)`. A wall change of d °F books `delta_f` = d (± 0.5) against the zone pair.

**INV-BOUND.** While `dev(E, P)` ≠ `zp(Z, P)`, URA issues at most one select of P on E per `ECOBEE_COMFORT_RECHECK_S`,
plus one per restart and one per change of `zp(Z, P)`.

Known accepted gap: the unchecked window. From a select until the settle (180 s) plus the next full tick (≤ 5 min), the
unit runs its own numbers. INV-PM's 2-tick bound includes it.

---

## 7. Deliverables

### D0: evidence (done, this plan §2)
No probe to build: F1-F5 were read from the Wigton recorder and config. The build README cites §2.

### D1: verdict producer, context answer, rung (single build)
E1-E11 as above.

**Acceptance**
- **Verify:** style `select`, zone pair Home 70/73, unit comfort Home 70/73 (fake state legs after the select): one
  `select_option home`, no `set_temperature`; verdict `match`; after 2 more full ticks still no write.
- **Verify:** same, unit comfort 70/75: tick 0 select; the first full tick after 180 s settles, verdict `mismatch`, R1
  writes `set_temperature` 70/73 on that tick; Repair `thermostat_comfort_mismatch_<E>_home` raised with placeholders
  70/75 vs 70/73; one HIGH NM. A second mismatching thermostat on the same day sends its own NM; the same one does not.
  Under the old code (rung 2 unconditional): no select ever. Under option C without the check: select and no range
  write. Three observations, three different outcomes.
- **Verify:** recheck: advance past `ECOBEE_COMFORT_RECHECK_S`; next S1 tick with P as target re-selects once; still
  wrong → range again; now right → stays a select and the Repair clears.
- **Verify:** pair change: editing Z's Home pair to equal the unit's comfort expires the verdict; next tick selects.
- **Verify:** unverifiable: select hold of Home, legs never settle (mode stays `heat`) past
  `ECOBEE_COMFORT_VERIFY_DEADLINE_S` → range written (once mode is heat_cool) or deferred as today; no comfort Repair;
  display verdict `unverifiable`.
- **Verify:** stored S10 composition for Home under `select` with a match verdict → range (composition), not select.
- **Verify:** a pin site (parametrized: S4, S7, A10, S11, S13 return, egress resume, S9) under `select` with a mismatch
  verdict writes a range; with match, selects.
- **Verify:** §9e gate (a/b) active at recheck expiry → no re-select until clear.
- **Verify:** a wall change during a matched select hold reads `manual`, books `delta_f` against `settled`, and raises NO
  comfort Repair.
- **Verify:** style `range` with own pair → R, byte-identical to v5.109.13 (no `comfort_checks` attr writes, no verdict
  computed). Carrier zone → no attr, no Repair, no NM.
- **Verify:** restart with a persisted settled select `held` → verdict unchecked, R2 re-select, fresh check.
- **Verify (display):** `comfort_ranges.home.device = {heat, cool, verdict, checked_at}`; `comfort_checks_today`
  increments once per check.
- **Test:** `quality/tests/test_ecobee_zone_preset_match.py::`
  - `test_match_selects_and_stays_select`
  - `test_mismatch_falls_back_to_range_same_tick`
  - `test_mismatch_repair_and_one_nm_per_day`
  - `test_recheck_after_period_reselects_once`
  - `test_pair_change_expires_verdict`
  - `test_unverifiable_deadline_holds_range_no_repair`
  - `test_stored_composition_beats_match_under_select`
  - `test_pin_sites_follow_verdict` (parametrized)
  - `test_gate_blocks_recheck_reselect`
  - `test_wall_change_under_matched_select_is_override_not_mismatch`
  - `test_range_style_byte_identical`
  - `test_carrier_generic_no_verdict`
  - `test_restart_rechecks_via_r2`
  - `test_raw_pair_compared_not_wire_range` (zone gap 3, configured min gap 5: unit 70/73 matches pair 70/73)
  - `test_verdict_keyed_by_held_label_not_target`
  - `test_device_comfort_is_pure_read`
  - `test_comfort_checks_display`
  - Lint: `_CTX.comfort_select_ok` single reader; `device_comfort` single caller.
  - **Mutation anchors (framing C):** (1) make rung 2 ignore the answer (always R) → `test_match_selects_and_stays_select`
    RED; (2) make it always True → `test_mismatch_falls_back_to_range_same_tick` RED; (3) neuter the
    `_note_comfort_match` S1 call → `test_mismatch_falls_back_to_range_same_tick` and the Repair test RED; (4) compare
    against `wire_range(zp)` → `test_raw_pair_compared_not_wire_range` RED; (5) drop the rung-3 fall-through →
    `test_stored_composition_beats_match_under_select` RED.
- **Live:** §9 L1-L6.

### D2: docs (same commit)
- STATE_OF_PLAY header entry; §4.1 adapter row (new read verb); §5b rows: (a) hold style `select` + own pair now selects
  and checks; (b) F3 (select state is not a readback; Downstairs `unknown`, Master Suite stale `home`); §10 ledger: the
  parent plan's §0.1 "A per-zone pair forces Branch R even under `select`, because the device cannot carry it" is
  superseded (it can, when its comfort is set to match; URA now checks).
- `PLANNING_ecobee_hold_and_per_zone_heat.md` §3.1: banner on rung 2 pointing here.
- Cards: ZONE-PRESET-MATCH-1 → building; PRESET-DRIVEN-1 `next` amended per O3.

---

## 8. Knobs

| Knob | Rung | Default | Why | Kill / back-out |
|---|---|---|---|---|
| `hvac_thermostat_hold_style` (existing) | 2 | `range` | installation property | `range` = this feature off, byte-identical |
| `ECOBEE_COMFORT_RECHECK_S` | 1 (`hvac_const.py`) | 86400 | bounds select + range churn on a wrong unit to one pair per day per preset; review-gated because it sets write volume | 0 = never recheck (mismatch latched until restart or pair change) |
| `ECOBEE_COMFORT_VERIFY_DEADLINE_S` | 1 | 900 | 180 s settle + up to two 5-min ticks; past this the select is treated as unverifiable | none needed (larger = longer on unverified numbers) |
| Match tolerance | reused `ECOBEE_RANGE_TOLERANCE_F` 0.5 via `echo_tolerance_f()` | — | the adapter's own read tolerance (D0b T = 0.50 °F) | — |

---

## 9. Live acceptance (Wigton)

**Order:**
1. Deploy (no restart while the house sleeps).
2. Leave per-zone values as they are (F4; O3). Do not clear them.
3. Operator/Omonele: set hold style "Use the thermostat's comfort settings" on Upstairs, Downstairs (one ZM zone; it
   mirrors to the sibling), Master Suite.
4. Omonele's app edits (PRESET-DRIVEN-1) can land before or after; the cycle validates both outcomes.

| # | One-shot read | Pass | Discriminates against |
|---|---|---|---|
| L1 | `climate_write` rows for the first S1 preset change after step 3 | one `select.select_option` per thermostat | rung 2 still forcing R (only `set_temperature`) |
| L2 | for any thermostat whose comfort does NOT yet match (expected before Omonele's edits: device Home 70/75 vs zone 71/74 on Upstairs) | a `set_temperature` with the zone pair within ≤ 2 full ticks of the select; Repair `thermostat_comfort_mismatch_*` present naming 70/75 vs 71/74; one HIGH NM | option C without the check (select stays on 70/75) |
| L3 | after Omonele's edits (or on a preset that already matches) | legs == zone pair, no `set_temperature` for that preset, `comfort_ranges.<preset>.device.verdict` = `match`, Repair cleared | a false mismatch (raw vs widened compare) |
| L4 | zone status `comfort_ranges` on the Master Suite zone (resolve the sensor through the registry by unique_id) | `home.device` shows the unit's numbers and verdict; `comfort_checks_today` > 0 after a preset change | silent producer |
| L5 | 24 h after step 3: count of `select.select_option` rows per thermostat per preset | ≤ 1 per preset change + ≤ 1 recheck per (thermostat, preset) | select/range churn |
| L6 | first wall change on any select-held unit | `override_detected` with `delta_f` against the zone pair; no comfort Repair | mismatch firing on a person's change |

Madrone: one-shot read after deploy. Zone 1-3 `climate_write` rows in the first hour have the same shape as the same
hour the day before; no new attribute on Carrier zones; no new Repair.

---

## 10. Non-goals
- N1 Writing ecobee comfort numbers (Branch D): HomeKit cannot (C40). Parked as before.
- N2 Continuous comparison of legs vs comfort during a hold (that is the arrester's job; §3.5 item 2).
- N3 Reading the Current Mode select state for anything (F3).
- N4 Persisting verdicts across restarts (§3.4).
- N5 Changing the default hold style (stays `range`).
- N6 Vacation pairs at Wigton, the DPM −7 low side, any DPM change.
- N7 Detecting the unit's schedule / Hold Action (O4 is an operator action; parent D-MEDIUM-2 blind spot unchanged).
- N8 Carrier device-profile verification (Carrier holds its own profiles; S10 already writes them).

---

## 11. Tier

**Tier 2-DB** (three framing-disjoint code reviews + framing G + live validation; README write-back), elevated by the
standing regression-prone rule (HVAC precedence; a cross-cutting branch decision).

Why not Tier 3: the value is consumed through ONE chokepoint (`_branch_for`, 4 callers in one file, all enumerated);
no new writer, funnel, borrow or shared primitive; the new path is reachable only under an opt-in style at one house;
style `range` (the default) and Carrier are byte-identical and pinned by goldens. Escalate to Tier 3 if the plan
review finds a branch consumer outside the four, or a write path that bypasses `_branch_for`.

Process:
- Plan: one adversarial plan review (completeness + build-prediction in one pass, greps re-run) + framing G (does it
  deliver "preset-driven, zone numbers, flag drift, brand split").
- Build: `ura-builder` (or `ura-super-builder` if escalated).
- Code reviews: A local correctness (match rule, tolerance, tuple order (cool, heat) vs `settled` (heat, cool) —
  asymmetric fixtures 70/73 vs 71/74); B state machine + restart + gates + recheck timing (no flap, INV-BOUND); C
  per-site mutation (the 5 anchors in D1); orchestrator re-greps `_branch_for(` callers and runs one mutation.
- Operator checkpoint before deploy (HVAC control at a second house).

---

## 12. Operator decisions (default in bold)

- **O1 Mismatch → hold the zone's numbers (range) + Repair + NM.** Alternative: stay on the select (preset-driven, the
  unit's numbers) and only flag. Default follows "where we are is a good fallback" and keeps the arrester measuring the
  numbers the operator configured.
- **O2 Recheck once a day per (thermostat, preset)** (`ECOBEE_COMFORT_RECHECK_S` 86400), plus at restart and when the
  zone's numbers change. Shorter = faster pickup of Omonele's app edits, more writes.
- **O3 Keep the per-zone values on Upstairs/Downstairs (already live) instead of clearing them.** This changes
  PRESET-DRIVEN-1's `next`: no clearing step; the values are what URA checks against, and the zone status shows the
  real numbers on all three zones.
- **O4 Ask Omonele, with the comfort edits, to set Hold Action "Until I change it"** (ruling 2026-10-06 a). F5 shows
  Upstairs ran its own schedule through 12-21; under a select hold a schedule step with "until next activity" ends
  URA's hold and reads as a person's change. Default yes; it is one setting per unit in the same app session.
- **O5 Tier 2-DB** (not 3), per §11.

---

## 13. Plan completion tracking (filled at cycle close)

| Item | Status | If not done: why, where tracked |
|---|---|---|
| D0 evidence | done in plan §2 | |
| D1 verdict + rung + Repair + display | | |
| D2 docs | | |
| Live L1-L6 + Madrone read | | |
