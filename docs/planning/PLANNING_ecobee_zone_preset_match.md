# Zone preset match: select Home/Sleep/Away when the thermostat carries the zone's numbers (WIGTON-ECOBEE-ZONE-PRESET-MATCH-1)

Status: PLAN, reviewed (`docs/reviews/REVIEW_plan_ecobee_zone_preset_match.md`, verdict FIX), all findings applied in
this revision; O1 decided by the operator 2026-12-23. Not built. Card WIGTON-ECOBEE-ZONE-PRESET-MATCH-1.
Related: WIGTON-ECOBEE-PRESET-DRIVEN-1 (operator-side app step, waiting on Omonele), DPM-PER-ZONE-HEAT-1 (per-zone
ranges, shipped in the v5.109.x line; Wigton runs v5.109.13). Planner: ura-planner.

I read `docs/Coordinator/HVAC_ARCHITECTURE_STATE_OF_PLAY.md` completely before writing this revision (header entries
through 2026-12-22, §0-§9e, the §10 ledger C1-C41, §11, §12), then the plan review. I re-assert no §10 claim. This plan
stands on C40 (a comfort select holds the DEVICE's numbers; HomeKit cannot write ecobee comfort temperatures) and C41
(the select can name a comfort outside heat_cool; n=1, not built on). It adds one fact to the C41 family (§2 F3) that
the build records in §5b.

Paths: `hvac*.py` are under `custom_components/universal_room_automation/domain_coordinators/`.

## Operator words (binding, verbatim)

- 2026-12-23: "Ok you know I like to be preset driven so changing the preset drives the temp."
- 2026-12-23: "I thought each thermostat could gets its own numbers and we can get as close to her stuff as possible vs
  one set of house numbers."
- 2026-12-23 (approved change): "URA treats each zone's own numbers as 'what that thermostat's Home/Sleep/Away should
  be', selects the mode, and flags it if the thermostat drifts from them. That removes the offset. It stays inside the
  shared HVAC logic, with the ecobee layer just sending the commands."
- 2026-12-23 (guard): "for any new hvac code Make sure as much brand logic separation is kept abstracted as possible,
  maintaining our split."
- **2026-12-23 (O1 decision, after the review's HIGH-2): "Stay if we can set the preset numbers directly. If not hold
  and flag".**

Memory `feedback_thermostat_brand_layer_is_thin_command_adapter`: the adapter only commands, reads and classifies per
brand; HVAC features and decisions live in the shared coordinator.

---

## 0. Bottom line

1. **The rule (capability, never brand).** For a zone with its own pair for preset P:
   - **The adapter can write a preset's own numbers** (today: Carrier, through `set_preset_range` →
     `ha_carrier.set_activity_setpoint`, S10): URA edits the preset to the zone's numbers, selects it and stays on it.
     This is existing S10 behaviour and is byte-identical; this plan does not touch it.
   - **The adapter cannot** (today: ecobee over HomeKit, C40): URA selects P only when the device's own comfort numbers
     for P match the zone's pair. If they do not, URA holds the zone's numbers as a range and flags the thermostat
     (Repair + one HIGH notice per thermostat per local day).
   The capability is one new adapter read, `can_write_preset_numbers()`. Every decision stays in `hvac.py`.
2. **How URA learns the device's numbers: it already does.** After a select, the existing option-C settle (`preset_of`
   → `_settle_candidate`, `hvac_strategy.py:1510-1519`, `:1576-1606`) snapshots the heat_cool legs at the end of the
   180 s echo window into `Held.settled`. Measured at Wigton 12-21 (§2 F1): HomeKit reports the comfort legs within 0-2 s
   of the select, in whole degrees. The plan adds one read verb that hands `settled` to the shared layer.
3. **Opt-in.** Only under hold style `select`. Hold style `range` (the default) leaves `_branch_for` rung 2 exactly as
   today. Carrier and Generic are byte-identical.
4. **What the operator gets on deploy, stated plainly.** Measured today, all three Wigton units mismatch (device Home
   70/75 on Upstairs and Master Suite, 72/77 on Downstairs vs zone Home 71/74, 70/73, 71/74). So after deploy and the
   style change, Wigton behaves exactly as now (range holds of the zone numbers) plus a Repair per mismatching
   thermostat and preset. **Wigton becomes preset-driven only after Omonele sets each ecobee's Comfort Settings
   (Home/Sleep/Away) to that zone's numbers** in the ecobee app, and, if the app refuses a 3 °F heat/cool gap, also
   lowers each unit's Heat/Cool Min Delta (Installation Settings → Thresholds) to 3 first. §5b records Min Delta 5 on
   Upstairs and Master Suite (2026-10-05); every Wigton Home/Sleep pair is a 3-4 °F gap, so with Min Delta 5 the units
   cannot carry those pairs and the check can never match. URA cannot make these edits (C40).
5. **Tier 2-DB** (3 framing-disjoint code reviews + framing G + live validation). §11 explains why not Tier 3.
6. **O3: keep the per-zone values on all Wigton zones** (live today, §2 F4). They are what URA checks the thermostat
   against. PRESET-DRIVEN-1's step "clear the per-zone ranges on Upstairs/Downstairs" is dropped.

---

## 1. Institutional context verified

### 1a. Config-first check (step 1b of the build gate)
Is there a setting that gives a preset-driven ecobee with each zone's own numbers? No.
- Hold style `select` with the per-zone pair set: rung 2 forces a range (`hvac_strategy.py:1457-1458`).
- Hold style `select` with the per-zone pair cleared: URA selects, but the zone baseline falls back to the house
  Seasonal Baseline, one set for all three thermostats; Master Suite's numbers differ from Upstairs/Downstairs (Home
  70/73 vs 71/74), so one house set cannot describe both. That is the offset the card names.
- House baseline set to Master Suite's numbers: moves the offset to Upstairs/Downstairs.
Code is needed for the match check. The rest is configuration (style, O3) and the operator-side app edits (§0.4).

### 1b. Docs read
| Doc | How | Relevance |
|---|---|---|
| `docs/Coordinator/HVAC_ARCHITECTURE_STATE_OF_PLAY.md` | complete | DPM-PER-ZONE-HEAT-1 Build 1/2 header entries, §4.1 adapter row, §4.2 S10 row (skip matrix), §5b, §9e gates, §10 C40/C41 |
| `docs/reviews/REVIEW_plan_ecobee_zone_preset_match.md` | complete | HIGH-1/2, MEDIUM-1..5, LOW-1..5 applied here |
| `docs/planning/PLANNING_ecobee_hold_and_per_zone_heat.md` | complete | rung ladder §3.1, parked option B "select, read back, upgrade", INV-EH/ZB/AR, D3 trip-wire |
| `docs/planning/PLANNING_hvac_w1c_p2_ecobee.md` | REV 4 / 4.1 sections via the two docs above | option C settle rules, R1-R4 |
| Kanban cards WIGTON-ECOBEE-PRESET-DRIVEN-1, WIGTON-ECOBEE-ZONE-PRESET-MATCH-1 | full | operator words, facts 2026-12-23 |

### 1c. Code read (`develop` @ `d95922fc3`, re-checked 2026-12-23)
| Code | What it does today |
|---|---|
| `hvac_strategy.py:152-227` `ProfileCapabilities.hold_via` | `preset` (Carrier) / `setpoint_range` (ecobee) / `unsupported` (Generic). Says how a HOLD is commanded, not whether a preset's numbers are writable |
| `hvac_strategy.py:449-454` `preset_holds_device_profile` | Carrier True. Used by the outside-rollout Repair (`hvac.py:7843`) |
| `hvac_strategy.py:653-657` Generic `set_preset_range` | `FAILED("preset_range_unsupported")` |
| `hvac_strategy.py:1057-1157` `AdapterContext`, `_ctx_hold_style`, `_ctx_zone_baseline`, `_ctx_zone_pair` | context reads, never raise |
| `hvac_strategy.py:1212-1255` `Held` | `label`, `mode`, `lo`, `hi`, `t_issued_wall`, `settled` (heat, cool); persisted in `__w1c_adapter` and rehydrated at boot |
| `hvac_strategy.py:1300` `_last_sent_select` | per-(zone, entity) select record, RAM, per process |
| `hvac_strategy.py:1437-1480` `_branch_for` | freeze → R; rung 2 own pair → R; stored composition → R; style `range` → R; vacation rung; unmapped → R; no select → R; else S |
| `hvac_strategy.py:1483-1561` `preset_of`; `:1576-1606` `_settle_candidate` | label inside 180 s; then lazy settle from the window-end state |
| `hvac_strategy.py:1675-1727` `hold_needs_reassert` | R1 branch ≠ `held.mode`; R2 not selected this boot; R3 legs left the range; R4 |
| `hvac_strategy.py:1729-1764` `reference_setpoints` | settled select → `settled`; unsettled select → zone baseline |
| `hvac_strategy.py:2200-2245` ecobee `set_preset_range` | step (1) store; (2) not held → skip; (3) branch S and held range → DOWNGRADE to a select in this call (`_hold_select`); (4) branch R → range |
| Callers of `_branch_for` | `:1696` hold_needs_reassert, `:2025` hold_preset, `:2103` pin_preset, `:2236` set_preset_range (review re-ran the grep: no other consumer, no select write outside `_hold_select` → `emit_select_comfort`) |
| `hvac.py:2426-2427` | `update_all_zones()` (climate refresh, where the lazy settle runs) then room conditions, before `_apply_house_state_presets` (`:2549`) |
| `hvac.py:2828-2840` | full-pass block at the top of `_apply_house_state_presets`: `refresh_hold_styles`, `refresh_preset_ranges` (return value discarded), `_check_zone_comfort_repairs()`, all before the per-zone loop |
| `hvac.py:2995-3015` | per-zone S1 loop; first `continue` is egress pause, then D7 night-trust, row-1 transient hold, pending-arm hold, ... |
| `hvac.py:3716` | `_note_hold_mismatch` call, AFTER those `continue`s |
| `hvac.py:7691-7797` | `_w1c_hold_style`, `zone_baseline`, `zone_own_pair`, `zone_comfort_ranges` |
| `hvac.py:7799-7887` `_check_zone_comfort_repairs` | level-triggered: builds `want`, deletes every raised key not in it; reload adoption by prefix list `_prefixes` |
| `hvac.py:7889-7952` `_note_hold_mismatch` | D3 trip-wire; NM once per thermostat per local day via `_hold_mismatch_nm_day` (`:7933`) |

### 1d. Prior-art scan: REUSE or BUILD, per piece
Greps 2026-12-23 over `const.py`, `hvac_const.py`, `config_flow.py`, `options_flow.py`, the entity platforms,
`domain_coordinators/*.py` and `docs/planning/*`:
- `comfort_match|device_comfort|COMFORT_RECHECK|comfort_mismatch` → no hits.
- `can_write_preset|preset_numbers|edits_device_profile` → no hits; `hold_via` (above) answers a different question.
- `_branch_for(` → definition + 4 callers. `settled` → only the option-C machinery.

| Piece | Verdict | Where / why |
|---|---|---|
| Capability "can this adapter write a preset's own numbers" | **BUILD** adapter read `can_write_preset_numbers() -> bool` | Base/Generic/ecobee False; Carrier True (its `set_preset_range` drives `set_activity_setpoint`). A fact about the brand's command surface, not a feature gate (INV-F) |
| Learning the device's comfort numbers | **REUSE** `Held.settled` + `_settle_candidate` | window-end rule already excludes a person's change after the window |
| Handing them to shared code | **BUILD** adapter read `device_comfort(hass, entity_id, preset) -> DeviceComfort \| None` | small result object: `cool`, `heat` (None until settled), `issued_wall`, `age_s`. Base returns None |
| Match rule, verdict store, recheck, expiry | **BUILD** in `hvac.py` | shared logic; no brand names |
| Match tolerance | **REUSE** `strategy.echo_tolerance_f()` (ecobee 0.5 °F) | no new knob |
| What the device should carry | **REUSE** `zone_own_pair` (`hvac.py:7755`), raw, never `wire_range`d | §3.2 |
| Branch decision input | **BUILD** context field `AdapterContext.comfort_select_ok(entity, preset) -> bool \| None` | same pattern as `hold_style` |
| Re-select after expiry | **REUSE** `hold_needs_reassert` R1 | no new write path |
| Repair | **EXTEND** `_check_zone_comfort_repairs` (new key + prefix, `want` built from the verdict store) | §3.5 |
| Notice | **BUILD** own per-thermostat day dict `_comfort_mismatch_nm_day`; **REUSE** `_s10_notify` | separate from `_hold_mismatch_nm_day` so the two trip-wires do not suppress each other |
| Display | **EXTEND** `zone_comfort_ranges` | reads the verdict store only |
| Persistence | **NONE** for verdicts; one RAM flag on rehydrated `Held` | §3.4 |
| Range fallback | **REUSE** Branch R unchanged | |
| Parked option B "select, read back, upgrade" (parent plan §3.1, trigger "operator wants the comfort name") | **REVIVED, narrowed** | trigger fired. Only under style `select` with a zone pair; the read-back is the existing settle |

### 1e. Memory bodies pulled
`feedback_thermostat_brand_layer_is_thin_command_adapter`, `feedback_config_first_before_code`,
`feedback_marginal_benefit_pushback`, `feedback_extend_existing_never_rebuild`, `feedback_fire_check_and_forward_trace`,
`feedback_coincidental_equality_masks_concept_split` (the C40 root cause), `feedback_no_restart_during_sleep`.

---

## 2. Evidence (measured 2026-12-23, read-only, Wigton recorder and config; F1 re-checked by the plan reviewer)

**F1. HomeKit reports the device comfort legs right after a select.** 12-21 window (CST):

| Time | Entity | Mode | low / high |
|---|---|---|---|
| 18:54:51 | `climate.master_closet_ecobee_downstairs` | heat_cool | 72 / 77 |
| 18:54:51 | `climate.game_room_ecobee_upstairs` | heat_cool | 70 / 75 |
| 18:54:51 | `climate.study_hallway_ecobee_master_suite` | heat_cool | 63 / 71 (transient) |
| 18:54:53 | `climate.study_hallway_ecobee_master_suite` | heat_cool | 70 / 75 |
| 18:55:34 - 19:01:01 | Upstairs, Master Suite | heat_cool | 70 / 75 (stable) |

Legs land within 0-2 s, one unit passes through a transient pair first, values are whole degrees. The window-end settle
reads the stable pair.

**F2.** The match compares `settled` with the zone pair, both whole degrees, within 0.5 °F. A 0.1 °C HomeKit step
(0.18 °F) is absorbed.

**F3. The Current Mode select state is not a usable readback (new §5b fact, extends C41).** Downstairs' select read
`unknown` at every recorded change 12-19 → 12-22 16:05, including after URA's 18:54:51 select. Master Suite's read
`home` 12-21 18:55 → 12-22 16:05 while URA held RANGES. The select is a write target only; this plan never reads it.

**F4. Live Wigton config (URA v5.109.13):** per-zone pairs equal Omonele's requested numbers, hold style `range`, min
gap 3:

| ZM zone | Thermostat | Home heat/cool | Sleep | Away |
|---|---|---|---|---|
| Back hallway, Entertainment Zone | Downstairs | 71/74 | 70/73 | 68/78 |
| Upstairs Zone | Upstairs | 71/74 | 70/73 | 68/78 |
| Master Suite | Master Suite | 70/73 | 69/73 | 67/77 |

No Vacation pair. `hvac_s10_rollout_zone_ids` = `zone_0, zone_1, zone_2`. Legs 12-23 02:47-02:53: Upstairs and
Downstairs 70/73, Master Suite 67/77: URA range-holds the zone numbers today.

**F5. The units run their own schedule.** Upstairs' select stepped `home` 06:30 → `unknown` 08:30 → `sleep` 23:30 most
days 12-12 to 12-21. Under a select hold with Hold Action "until next activity" a schedule step ends URA's hold (Repair
`thermostat_hold_action_not_set` territory, ruling 2026-10-06 a; parent D-MEDIUM-2). O4.

**F6. Device comfort today vs zone pairs (Home):** Upstairs 70/75 vs 71/74; Master Suite 70/75 vs 70/73; Downstairs
72/77 vs 71/74. All mismatch (§0.4).

---

## 3. Design

### 3.1 The capability split (shared side decides, adapter answers)
`Strategy.can_write_preset_numbers() -> bool`: base False; `CarrierStrategy` True; `EcobeeHomeKitStrategy` False;
`GenericStrategy` False. Docstring: "True when this brand can set a named preset's own heat/cool numbers on the device
(Carrier: `set_activity_setpoint`). A read of the command surface, not a feature gate."

- **True** → nothing in this plan applies. S10 edits the preset, S1 holds it by name, URA stays on it (existing,
  byte-identical, 168 goldens). `_note_comfort_match` returns at once.
- **False** → the match check below applies to zones whose thermostat is hold style `select` and has an own pair for
  P. For an adapter whose `device_comfort` is always None (Generic), no verdict is ever produced and rung 2 is never
  reached (Generic has no `_branch_for`), so the path is inert.

No `hvac.py` line names a brand, a platform or a strategy class (INV-F lint covers it).

### 3.2 The rung (ecobee adapter, `_branch_for`)
1. freeze → R (unchanged)
2. own zone pair for (zone(E), P):
   - style `range` or unwired context → R (unchanged, byte-identical)
   - style `select` → `_ctx_comfort_select_ok(E, P)`: not True → R; True → **fall through to rung 3** (not to rung 5)
3. stored S10 composition → R (unchanged; still beats a True answer, because the device cannot carry DPM numbers)
4. style `range` → R (unchanged)
5. option-C ladder (unchanged)

`_ctx_comfort_select_ok`: unwired → None; raises → None. None → R (today's behaviour).

### 3.3 The match rule (shared side, `hvac.py`)
For thermostat E (of HVAC zone Z, adapter that cannot write preset numbers, style `select`) and comfort preset P (home,
sleep, away; `wake` maps to home through `ECOBEE_SELECT_OPTION_FOR` and is never an S1 target; vacation reaches a
select only through the existing vacation rung, which selects `away`):

- `want = zone_own_pair(Z, P)` as (cool, heat), the RAW configured pair. Never `wire_range` it: the device's comfort
  is bounded by its own Min Delta, not URA's min gap.
- `dc = strategy.device_comfort(hass, E, P)`. Returns a result only for a select hold of P **issued by this process**
  (§3.4); `dc.cool`/`dc.heat` are set once settled (tuple order converted from `settled` (heat, cool)).
- **A check is one settle.** Identity = `(E, P, dc.issued_wall)`. A check runs when `dc` carries a settle whose
  identity has not been checked yet. Every new settle is checked, so a re-select after an app edit, an arrester S4
  pin, a borrow return or a recheck each produce a fresh verdict. A verdict is never latched across settles.
- Verdicts per (E, P):
  - **unchecked** (no verdict, or expired): `comfort_select_ok` → True.
  - **match**: both legs within `strategy.echo_tolerance_f()` → True. Holds until the next settle is checked or the
    pair changes.
  - **mismatch**: either leg outside → False until expiry. Repair + notice (§3.5).
  - **unverifiable**: a select of P issued this process has age `dc.age_s` > `THERMOSTAT_COMFORT_VERIFY_DEADLINE_S` and
    still no settle (mode never reached heat_cool, or the settle refused every state) → False. One INFO, no Repair,
    shown in the display.
- **Expiry → unchecked:**
  - mismatch: after `THERMOSTAT_COMFORT_RECHECK_S`; at once when Z's own pair for P changes; at restart (RAM).
  - unverifiable: **on the first full tick where E reads heat_cool with both legs numeric** (the reason it could not
    settle is gone), or the mismatch triggers above, whichever is first. It does not sit for 24 h.
  - match: replaced by the next check; cleared when the pair changes.
- Expiry makes `_branch_for` answer S again; `hold_needs_reassert` R1 (branch S vs held range) re-selects on the next
  S1 tick where P is the target and no §9e gate holds. Cost while a unit stays wrong: one select + one range write per
  (E, P) per recheck period, plus up to one settle window and one tick on the device's numbers.

### 3.4 Only this process's selects count (review MEDIUM-1)
`Held` is persisted and rehydrated; a rehydrated `settled` describes the device as it was before HA went down, and a
rehydrated unsettled select would be instantly past the deadline. Rule: rehydration marks each `Held` with a RAM-only
flag `from_storage = True` (never persisted; every new select or range stamps a fresh `Held` with False).
`device_comfort` returns None for a `from_storage` hold. So at boot every (E, P) is unchecked, R2 re-selects once (it
already does, `_last_sent_select` is per process), and that select is the check. Verdicts and the checked-identity set
are RAM. A unit that stays wrong costs one extra select + range per restart. Accepted.

### 3.5 Where the producer runs (review HIGH-1) and the flag (review MEDIUM-2)
**Producer site.** `HVACCoordinator._note_comfort_matches()` runs once per FULL pass, inside the full-pass block at the
top of `_apply_house_state_presets` (`hvac.py:2828-2840`), after `refresh_preset_ranges()` and immediately BEFORE
`_check_zone_comfort_repairs()`. It loops over every zone (and every thermostat once), keyed on the HELD label, not on
S1's target, so it needs nothing from the per-zone S1 loop. The settle has already run this tick in `update_all_zones()`
(`hvac.py:2426`). Consequences:
- No per-zone `continue` (egress, D7 night-trust, row-1 transient hold, pending-arm hold, gates) can skip it. A
  `continue` branch still writes nothing, but its verdict, Repair and pin-site answer are current.
- A mismatch found on tick N is a range hold on tick N through R1, and the Repair is raised on tick N.
- Fast (zone-scoped) runs read verdicts, never write them.
- Egress / observation mode: verdicts are still computed (a read); writes are governed by their existing gates.

**E10.** `refresh_preset_ranges()` returns the zones whose config changed; today the result is discarded
(`hvac.py:2836-2838`). The build keeps it and expires that zone's verdicts. It also lists zones whose only change was
the min gap; expiring those costs at most one extra re-select. Accepted, stated.

**Repair.** `_check_zone_comfort_repairs` gains key `thermostat_comfort_mismatch_<entity>_<preset>`. Its `want` set is
built inside the evaluator from the verdict store (every (E, P) whose verdict is mismatch); the prefix is added to
`_prefixes` so CM-reload adoption deletes orphans. Raised and cleared only by this evaluator (level-triggered), never
from another site. Placeholders: thermostat, preset, the unit's heat/cool, the zone's heat/cool, and the fix: "Set
<preset> in the ecobee app to heat X, cool Y (lower the unit's Heat/Cool Min Delta first if the app refuses the gap),
or change this zone's numbers."

**Notice.** One HIGH NM per thermostat per local day, via `_s10_notify`, deduped by a NEW dict
`_comfort_mismatch_nm_day` (never `_hold_mismatch_nm_day`). Sent from `_note_comfort_matches` when a check produces a
new mismatch.

### 3.6 Drift: what "flags it" means
1. **The unit's comfort setting differs from the zone's numbers** (never set, or edited in the app). Seen at the next
   settle. Range fallback + Repair + notice + display. Cleared when a later settle matches.
2. **The legs move away from `settled` during a select hold** (wall change, schedule step, app edit mid-hold). Existing
   path: `preset_of` reads `manual`, the arrester books it against `settled`. Not a comfort mismatch. If the arrester
   (or anything else) then re-selects, that new select settles and is checked (§3.3), so an app edit is caught at the
   very next select, not at the daily recheck.

**Fire check.** The verdict is a new producer with zero history. Trip-wires: the Repair and notice; the visible
`unverifiable` verdict; display `comfort_checks` per preset (`verdict`, `device`, `zone`, `checked_at`) and per-zone
`comfort_checks_today` (counts settles checked). A select-style zone with an own pair showing `comfort_checks_today = 0`
across a day with preset changes is a visible zero-fire. D3 still covers "the unit is not holding what URA thinks".

**Forward trace.** verdict → `comfort_select_ok` → `_branch_for` → `hold_preset` / `pin_preset` / `set_preset_range`
/ `hold_needs_reassert` → `emit_select_comfort` or `emit_set_temperature` → device legs → `held` →
`reference_setpoints` → arrester delta.

### 3.7 Interactions
| Surface | Effect |
|---|---|
| S10 / DPM stored composition | Rung 3 still forces R under `select`. With DPM off, `_s10_desired` = zone pair and `set_preset_range` deletes a stored range equal to `_baseline_wire`, so nothing is stored and selection proceeds |
| **S10 `set_preset_range` step (3) — the fifth reach (review MEDIUM-4)** | When the branch for a held range flips to S (verdict expired or pair changed), S10 can DOWNGRADE the held range to a select in the same call (`hvac_strategy.py:2213-2241`). S10's skip matrix covers rollout, unreadable, settle, egress, gate a/b, same-tick S1, live borrow (gate e), AC reset; it does NOT cover gate (c) (arrester grace/compromise). Rule: the step-(3) downgrade is a select write and must respect the same §9e gates S1 does. The ecobee `set_preset_range` passes its `gate` callable to `_hold_select` today; the build makes S10's gate for this call include `_reassert_refused(zone)` (gates a/b, c, e), so under gate (c) step (3) returns SKIPPED (no select) and the next ungated S1/S10 tick selects. Same chokepoint, so not a Tier-3 trigger. Test `test_s10_downgrade_respects_gate_c` |
| Borrows and their returns | Returns pin through `pin_preset` → `_branch_for` → select when match/unchecked, range when mismatch; a return select starts a fresh settle and so a fresh check. No borrow code changes |
| Arrester reference | Unsettled select: zone pair (by code). Settled matched select: `settled` ≈ zone pair. Mismatch: range hold of the zone pair. Accepted window (review LOW-4): between a settle taken by an arrester-event read and the next full pass, `reference_setpoints` returns the device's `settled` numbers even if they mismatch; a wall change in that window is measured against the device's numbers. At most one tick |
| Startup audit | No verdicts at boot; rehydrated `held` is a reference as today; R2 re-selects; that select is the check |
| §9e gates | Unchanged. A gated zone is not re-selected; its verdict stays current because the producer runs outside the S1 loop |
| D3 trip-wire | Unchanged, separate notice dict |
| Hold Action / unit schedule (F5) | Unchanged hazard; O4 |
| Carrier | `can_write_preset_numbers()` True → producer returns at once; no attr, Repair, notice. 168 goldens untouched |
| Generic | `device_comfort` None → no verdict; never reaches `_branch_for` |
| Sibling zones on one thermostat (Downstairs) | `zone_own_pair` is conflict-aware; a conflicting preset has no own pair → rung 2 not reached → option C on the device's numbers (today's behaviour under `select`). Verdicts keyed by thermostat |
| Vacation | No Vacation pair at Wigton → R with house numbers (today). With vacation pair == away pair the rung selects `away` and the check compares the away settle with the away pair |
| Freeze | Rung 1 |
| Downstairs select reads `unknown` (F3) | Irrelevant: written, never read |

---

## 4. Producer and consumer checks

**Value A: the comfort verdict per (thermostat, preset).**
- Producer: `_note_comfort_matches` from `device_comfort` (adapter read of `Held.settled`, this process only) and
  `zone_own_pair` (config). `settled` capture is live since v5.103.41; F1 shows legs arrive whole and stable within 2 s;
  pairs are live config (F4). Ground truth: the unit's legs in the recorder right after a select.
- Fire check: zero history. Trip-wires §3.6.
- Consumers: `_ctx_comfort_select_ok` in `_branch_for` rung 2 (trust: picks the write verb) via all four `_branch_for`
  callers, including S10's step-(3) downgrade; `_check_zone_comfort_repairs` (trust: operator page); notice;
  `zone_comfort_ranges` (display, reads the store only).

**Value B: `Held.settled` (existing).** Producer: `preset_of` lazy settle (fired 12-21 on Upstairs and Master Suite).
New consumer: `device_comfort` (read only, this-process holds only).

**Value C: `can_write_preset_numbers()` (new, static per adapter).** Consumer: `_note_comfort_matches` early return.
Nothing else reads it.

**Value D: the ecobee branch (existing).** Consumers: the four `_branch_for` callers.

---

## 5. Emission / decision-site enumeration (re-run by the plan reviewer; the code reviews re-run it again)

| Site | Change |
|---|---|
| E1 `hvac_strategy._branch_for` rung 2 | style-aware, reads `_ctx_comfort_select_ok`, falls through to rung 3 on True |
| E2 `AdapterContext` + `set_adapter_context` + teardown | optional field `comfort_select_ok` (default None) |
| E3 `hvac_strategy._ctx_comfort_select_ok(entity, preset)` | never raises, None when unwired |
| E4 `Strategy.can_write_preset_numbers()` | base False, Carrier True |
| E5 `Strategy.device_comfort` + `Held.from_storage` (RAM flag set at rehydration) | base None; ecobee read of this-process select holds |
| E6 `hvac.py` `set_adapter_context(...)` (`:437`) | `comfort_select_ok=self._w1c_comfort_select_ok` |
| E7 `hvac.py` `_w1c_comfort_select_ok(entity, preset)` | verdict lookup |
| E8 `hvac.py` `_note_comfort_matches()` called in the full-pass block before `_check_zone_comfort_repairs()` | producer, notice |
| E9 `hvac.py` `_check_zone_comfort_repairs` | `want` from verdict store, new prefix |
| E10 `hvac.py` `refresh_preset_ranges()` result | kept; expires changed zones' verdicts |
| E11 `hvac.py` `zone_comfort_ranges` | `device` block per preset + `comfort_checks_today`, from the verdict store only (so `device_comfort` keeps one caller) |
| E12 S10 gate for `set_preset_range` (the step-(3) downgrade) | includes `_reassert_refused(zone)` for the select |
| E13 `hvac_const.py` | `THERMOSTAT_COMFORT_RECHECK_S`, `THERMOSTAT_COMFORT_VERIFY_DEADLINE_S`, `THERMOSTAT_COMFORT_MISMATCH_REPAIR` |
| E14 `strings.json` + `translations/en.json` | `issues.thermostat_comfort_mismatch.{title,description}`; hold-style selector description: "Use the thermostat's comfort settings: URA selects Home/Sleep/Away when the thermostat's own numbers match this zone's; if not, it holds this zone's numbers and raises a Repair" |

Untouched on purpose: `preset_of`, `_settle_candidate`, `hold_needs_reassert`, `reference_setpoints`, the five funnels,
borrow code, B1, the §9e gate logic itself, Carrier/Generic command paths.

Lint (extend `quality/tests/test_hvac_zone_baseline_lint.py` or a new one): `_CTX.comfort_select_ok` read only by
`_ctx_comfort_select_ok`; `device_comfort` called only by `_note_comfort_matches` and tests; no brand name in the new
`hvac.py` code (existing INV-F lint).

---

## 6. Falsifiable invariants

Notation: E an adapter thermostat with `can_write_preset_numbers()` False, zone Z, style `select`, P a comfort preset
with own pair `zp(Z, P)` = (cool, heat). `dev(E, P)` = the unit's comfort for P (ground truth: legs right after
selecting P).

**INV-PM (the one the cycle must guarantee).** Under the parent plan's INV-EH preconditions (enabled, not observing,
readable, heat_cool, no freeze, no egress pause, no §9e gate, S1 reaches the decision), at the end of the second full
tick after the start of URA's hold of P, E's legs equal `zp(Z, P)` within 0.5 °F whatever `dev(E, P)` is; and if
`dev(E, P)` equals `zp(Z, P)` within 0.5 °F, the hold is a select (one `select.select_option` row, zero
`set_temperature` rows for P). Broken by any reachable path that leaves the unit on numbers different from the zone pair
for longer than one settle window plus one full tick: a verdict skipped by a `continue`; a stored composition skipped
under `select`; a verdict keyed by S1 target instead of the held label; a verdict latched across settles; a pin site or
S10's step-(3) downgrade that reaches select while the verdict says mismatch; a recheck or downgrade that selects under a
§9e gate; a verdict derived from a rehydrated settle.

**INV-PM-CAP (capability, not brand).** For any adapter with `can_write_preset_numbers()` True, no verdict, Repair,
notice or attribute is produced, and every write is byte-identical to v5.109.13. No new `hvac.py` code branches on brand.

**INV-PM-C (byte-identical elsewhere).** No change in any write, ledger row, Repair or attribute for Carrier, Generic, or
an ecobee zone with style `range`. Pinned by the 168 W1-C P1 goldens, the option-C suite and the Build 1/2 suites, with
no test or fake edited (except fakes that build `AdapterContext` positionally, if any).

**INV-AR-PM.** On E under style `select` with an own pair for P, `reference_setpoints(E, P)` is within 0.5 °F of
`zp(Z, P)` on every full pass, except the accepted window between an off-pass settle and the next full pass (§3.7).

**INV-BOUND.** While `dev(E, P)` ≠ `zp(Z, P)`, URA issues at most one select of P on E per
`THERMOSTAT_COMFORT_RECHECK_S`, plus one per restart, one per change of `zp(Z, P)`, and one per select caused by another
writer (arrester pin, borrow return), each of which is itself a check.

Accepted gap: from a select until the settle (180 s) plus the next full tick (≤ 5 min) the unit runs its own numbers.

---

## 7. Deliverables

### D0: evidence (done, §2)

### D1: capability, verdict producer, context answer, rung, Repair, notice, display (single build)
E1-E14.

**Acceptance**
- **Verify:** zone pair Home 70/73, unit comfort Home 70/73: one `select_option home`, no `set_temperature`; verdict
  `match`; 2 more full ticks, no write.
- **Verify:** unit comfort 70/75: tick 0 select; first full tick after 180 s: verdict `mismatch`, R1 writes
  `set_temperature` 70/73 on that tick; Repair raised on that tick with 70/75 vs 70/73; one HIGH NM. A second
  mismatching thermostat the same day sends its own NM; the same one does not; a D3 NM the same day does not suppress
  it (separate dict). Discriminates: old code (rung 2 unconditional) never selects; option C without the check selects
  and never writes a range.
- **Verify (HIGH-1):** same mismatch while the zone takes the D7 night-trust `continue` (and, parametrized, row-1
  transient hold and pending-arm hold) every tick: verdict and Repair still produced; a borrow-return `pin_preset` in
  that window writes a range, not a select.
- **Verify (MEDIUM-3):** matched select; app edit changes the device's Home to 70/75; arrester S4 re-selects; the new
  settle is checked → mismatch → range + Repair on that pass, not at the daily recheck.
- **Verify:** recheck: past `THERMOSTAT_COMFORT_RECHECK_S`, next S1 tick with P as target re-selects once; still wrong
  → range; now right → stays select, Repair cleared.
- **Verify:** pair change expires the verdict; next tick selects.
- **Verify (MEDIUM-5):** select while the unit is in `heat` → past the deadline `unverifiable`, range held (once
  heat_cool) or deferred as today, no Repair; on the first full tick reading heat_cool with numeric legs the verdict
  expires and the next S1 tick re-selects.
- **Verify (MEDIUM-1):** restart with a persisted settled select `held` (matching or not) and a persisted unsettled one
  older than the deadline: first full tick has no verdict for either (unchecked, not match, not unverifiable); R2
  re-selects; the fresh settle decides.
- **Verify (MEDIUM-4):** S10 reaching `set_preset_range(home)` on a held range after the verdict expires: with gate (c)
  armed → SKIPPED, no select; gate clear → one select.
- **Verify:** stored S10 composition under `select` with a match verdict → range, not select.
- **Verify:** pin sites (parametrized: S4, S7, A10, S11, S13 return, egress resume, S9) follow the verdict.
- **Verify:** §9e gate (a/b) at expiry → no re-select until clear.
- **Verify:** wall change during a matched select hold → `manual`, `delta_f` against `settled`, no comfort Repair.
- **Verify (capability):** a fake adapter with `can_write_preset_numbers()` True and a `select`-style zone with own
  pairs → no verdict, no attr, no Repair (proves the rule is the capability, not the class).
- **Verify:** style `range` → byte-identical to v5.109.13. Carrier zone → no attr, Repair or NM.
- **Verify (display):** `comfort_ranges.home.device = {heat, cool, verdict, checked_at}`; `comfort_checks_today` +1 per
  settle checked.
- **Test:** `quality/tests/test_ecobee_zone_preset_match.py::`
  `test_match_selects_and_stays_select`, `test_mismatch_falls_back_to_range_same_tick`,
  `test_mismatch_repair_and_one_nm_per_day`, `test_comfort_nm_independent_of_hold_mismatch_nm`,
  `test_verdict_computed_on_d7_and_row1_hold_ticks` (parametrized incl. pending-arm),
  `test_new_settle_after_reselect_rechecks`, `test_recheck_after_period_reselects_once`,
  `test_pair_change_expires_verdict`, `test_unverifiable_clears_on_first_heat_cool_tick`,
  `test_restart_ignores_rehydrated_settle`, `test_s10_downgrade_respects_gate_c`,
  `test_stored_composition_beats_match_under_select`, `test_pin_sites_follow_verdict` (parametrized),
  `test_gate_blocks_recheck_reselect`, `test_wall_change_under_matched_select_is_override_not_mismatch`,
  `test_capability_not_brand_decides`, `test_range_style_byte_identical`, `test_carrier_generic_no_verdict`,
  `test_raw_pair_compared_not_wire_range` (zone gap 3, min gap 5: unit 70/73 matches pair 70/73),
  `test_verdict_keyed_by_held_label_not_target`, `test_device_comfort_is_pure_read`, `test_comfort_checks_display`;
  lint: `_CTX.comfort_select_ok` single reader, `device_comfort` single caller.
- **Mutation anchors (framing C):** (1) rung 2 ignores the answer (always R) → `test_match_selects_and_stays_select`
  RED; (2) always True → `test_mismatch_falls_back_to_range_same_tick` RED; (3) move the producer call into the S1 loop
  after the D7 `continue` → `test_verdict_computed_on_d7_and_row1_hold_ticks` RED; (4) compare `wire_range(zp)` →
  `test_raw_pair_compared_not_wire_range` RED; (5) drop the rung-3 fall-through →
  `test_stored_composition_beats_match_under_select` RED; (6) ignore `from_storage` →
  `test_restart_ignores_rehydrated_settle` RED; (7) latch match across settles →
  `test_new_settle_after_reselect_rechecks` RED; (8) drop the gate from S10's downgrade →
  `test_s10_downgrade_respects_gate_c` RED; (9) reuse `_hold_mismatch_nm_day` →
  `test_comfort_nm_independent_of_hold_mismatch_nm` RED.
- **Live:** §9 L1-L6.

### D2: docs (same commit)
- STATE_OF_PLAY header entry; §4.1 adapter row (two new read verbs, the capability rule); §5b rows: (a) hold style
  `select` + own pair now selects when the device's comfort matches, else range + Repair; (b) F3; §10 ledger: the parent
  plan's "a per-zone pair forces Branch R even under `select`, because the device cannot carry it" is superseded (it can
  when its comfort is set to match; URA now checks).
- `PLANNING_ecobee_hold_and_per_zone_heat.md` §3.1: banner on rung 2 pointing here.
- Cards: ZONE-PRESET-MATCH-1 → building; PRESET-DRIVEN-1 `next` amended per O3 and §0.4 (app comfort edits + Min Delta).

---

## 8. Knobs

| Knob | Rung | Default | Why | Kill / back-out |
|---|---|---|---|---|
| `hvac_thermostat_hold_style` (existing) | 2 | `range` | installation property | `range` = this feature off, byte-identical |
| `THERMOSTAT_COMFORT_RECHECK_S` | 1 (`hvac_const.py`) | 86400 | bounds select + range churn on a wrong unit to one pair per (thermostat, preset) per day; sets write volume, so review-gated | 0 = never recheck by time (mismatch held until restart, pair change or another writer's select) |
| `THERMOSTAT_COMFORT_VERIFY_DEADLINE_S` | 1 | 900 | 180 s settle + up to two 5-min ticks | none needed |
| Match tolerance | reused `ECOBEE_RANGE_TOLERANCE_F` 0.5 via `echo_tolerance_f()` | — | the adapter's own read tolerance | — |

Names are brand-neutral (review LOW-1): the shared rule consumes them.

---

## 9. Live acceptance (Wigton)

**Dependencies, plainly:** preset-driven at Wigton = this build deployed AND style `select` set AND Omonele's ecobee app
edits (each unit's Home/Sleep/Away comfort = that zone's numbers, Min Delta lowered to 3 if needed). Until the app
edits land, behaviour = today's range hold + a Repair per mismatching (thermostat, preset).

**Order:**
1. Deploy (no restart while the house sleeps).
2. Leave per-zone values as they are (O3).
3. Set hold style "Use the thermostat's comfort settings" on Upstairs, Downstairs (one ZM zone; mirrors to the sibling)
   and Master Suite.
4. Omonele's app edits (PRESET-DRIVEN-1) land before or after; the cycle validates both outcomes.

| # | One-shot read | Pass | Discriminates against |
|---|---|---|---|
| L1 | `climate_write` rows for the first S1 preset change after step 3 | one `select.select_option` per thermostat | rung 2 still forcing R |
| L2 | a thermostat whose comfort does not match yet (expected before the app edits: Upstairs Home 70/75 vs 71/74) | `set_temperature` with the zone pair within ≤ 2 full ticks of the select; Repair `thermostat_comfort_mismatch_*` naming 70/75 vs 71/74; one HIGH NM | option C without the check |
| L3 | after the app edits (or on a preset that already matches) | legs == zone pair, no `set_temperature` for that preset, verdict `match`, Repair cleared | a false mismatch (raw vs widened compare) |
| L4 | zone status `comfort_ranges` on Master Suite (sensor resolved through the registry by unique_id) | `home.device` shows the unit's numbers and verdict; `comfort_checks_today` > 0 after a preset change | silent producer |
| L5 | 24 h after step 3: `select.select_option` rows per thermostat per preset | ≤ 1 per preset change + ≤ 1 recheck + ≤ 1 per other-writer select | churn |
| L6 | first wall change on a select-held unit | `override_detected` with `delta_f` against the zone pair; no comfort Repair | mismatch firing on a person's change |

Madrone: one-shot read after deploy. Zone 1-3 `climate_write` rows in the first hour have the same shape as the same
hour the day before; no new attribute on Carrier zones; no new Repair.

---

## 10. Non-goals
- N1 Writing ecobee comfort numbers (Branch D): HomeKit cannot (C40). Parked as before.
- N2 Continuous comparison of legs vs comfort during a hold (the arrester's job; §3.6 item 2).
- N3 Reading the Current Mode select state for anything (F3).
- N4 Persisting verdicts across restarts (§3.4).
- N5 Changing the default hold style (stays `range`).
- N6 Vacation pairs at Wigton, the DPM −7 low side, any DPM change.
- N7 Detecting the unit's schedule / Hold Action (O4 is an operator action).
- N8 Any change to the Carrier path (it already edits and holds presets; the capability rule leaves it byte-identical).
- N9 Recording policy for `checked_at` (review LOW-3): the `comfort_ranges` attribute is already recorded; the extra
  churn is at most one change per settle per zone (a few per day). Accepted; Carrier and style-`range` attributes stay
  byte-identical.

---

## 11. Tier

**Tier 2-DB** (three framing-disjoint code reviews + framing G + live validation; README write-back), elevated by the
standing regression-prone rule (HVAC precedence; a cross-cutting branch decision).

Why not Tier 3: the verdict is consumed through ONE chokepoint (`_branch_for`, 4 callers in one file, all enumerated
and re-verified by the plan review, including S10's step-(3) downgrade); no new writer, funnel, borrow or shared
primitive; the new path is reachable only under an opt-in style; style `range` and Carrier are byte-identical and
pinned by goldens. Escalate if a code review finds a branch consumer outside the four or a select write that bypasses
`_branch_for`.

Process:
- Plan: reviewed once (completeness + build-prediction + framing G); findings applied here.
- Build: `ura-builder`.
- Code reviews: A local correctness (match rule, tolerance, tuple order (cool, heat) vs `settled` (heat, cool) with
  asymmetric fixtures 70/73 vs 71/74, `from_storage`); B state machine + restart + gates + recheck/expiry timing (no
  flap, INV-BOUND, S10 downgrade gate); C per-site mutation (the 9 anchors). Framing G at code review: capability rule,
  not brand; preset-driven when matched. Orchestrator re-greps `_branch_for(` callers and runs one mutation.
- Operator checkpoint before deploy (HVAC control at a second house).

---

## 12. Operator decisions

- **O1 DECIDED 2026-12-23:** "Stay if we can set the preset numbers directly. If not hold and flag". Written as the
  capability rule in §0.1 / §3.1. Consequence accepted with it: Wigton is preset-driven only after the app edits (§0.4).
- **O2 Recheck once a day per (thermostat, preset)** (`THERMOSTAT_COMFORT_RECHECK_S` 86400), plus at restart, at a
  pair change, and at every select by another writer. Default.
- **O3 DECIDED: keep the per-zone values on all Wigton zones** (do not clear them). PRESET-DRIVEN-1's `next` loses its
  clearing step.
- **O4 Ask Omonele, with the comfort edits, to set Hold Action "Until I change it"** (ruling 2026-10-06 a) and, if the
  app refuses a 3 °F gap, Heat/Cool Min Delta 3. Default yes; same app session.
- **O5 Tier 2-DB**, per §11.

---

## 13. Review findings applied (`REVIEW_plan_ecobee_zone_preset_match.md`)

| Finding | Where fixed |
|---|---|
| HIGH-1 producer after S1 `continue`s | §3.5 producer site; test + mutation anchor 3 |
| HIGH-2 O1 is an operator call | §0.1, §0.4, §3.1, §9 dependencies, §12 O1 (decided, quoted) |
| MEDIUM-1 rehydrated settle at boot | §3.4 `from_storage`; mutation anchor 6 |
| MEDIUM-2 Repair plumbing | §3.5: `want` built in the evaluator from the store, producer runs before it, own NM dict; anchor 9 |
| MEDIUM-3 verdict per settle | §3.3 "a check is one settle"; anchor 7 |
| MEDIUM-4 S10 step-(3) downgrade | §3.7 row, E12; anchor 8 |
| MEDIUM-5 unverifiable 24 h | §3.3 expiry on first readable heat_cool tick |
| LOW-1 brand-named constants | §8 `THERMOSTAT_COMFORT_*` |
| LOW-2 E10 return value | §3.5 E10 note |
| LOW-3 display churn | N9 |
| LOW-4 INV-AR-PM wording | §3.7 arrester row, §6 INV-AR-PM |
| LOW-5 lint vs display | E11, §5 lint |

## 14. Plan completion tracking (filled at cycle close)

| Item | Status | If not done: why, where tracked |
|---|---|---|
| D0 evidence | done in §2 | |
| D1 capability + verdict + rung + Repair + notice + display | built `feat/ecobee-preset-match` (v5.109.16 draft); builder notes in README_v5.109.16 (E10 replaced by a stored-pair compare; unverifiable expiry also requires the select to be gone) | |
| D2 docs | STATE_OF_PLAY header + §4.1 + §5b + §10 C43; parent plan rung-2 banner; README | kanban card moves left to the orchestrator (board shared with a concurrent builder) |
| Live L1-L6 + Madrone read | | |
