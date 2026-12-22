# ecobee holds URA's numbers + per-zone comfort ranges (DPM-PER-ZONE-HEAT-1)

Status: PLAN, not reviewed, not built. Date 2026-12-21. Cards: DPM-PER-ZONE-HEAT-1 (rescoped), WIGTON-URA-REENABLE-1
(Stage 3, blocked on this). Planner: ura-planner.

I read `docs/Coordinator/HVAC_ARCHITECTURE_STATE_OF_PLAY.md` completely (header entries, §4.1, the W1-C P2 / option C
notes at lines ~57-74 and ~110-142, §5b, §9e, §10 C1-C39) before writing anything. I re-assert no §10 claim. This plan
adds two ledger rows (C40, C41) in the same commit.

Operator, verbatim (2026-12-21): "Do it without her. Ura manages thermostats and actually has an arrester to manage
changes. We should use that." / "I thought we built this already ?" Standing constraint: portability is imperative;
nobody should have to edit thermostat comfort settings by hand for URA to hold the right numbers.

---

## 0. Bottom line

1. **ecobee: hold a range by default (Branch R), not the comfort select (Branch S).** Option B already exists, was
   Tier-3 reviewed and shipped (v5.103.40), and is still the Branch R code path. The change is the `_branch_for`
   default plus one per-thermostat knob that keeps option C available as an opt-in. I reject the two alternatives
   (select-then-readback-upgrade, learn device legs) on marginal-benefit grounds (§3).
2. **Per-zone comfort ranges go in the BASELINE layer, not the override engine.** Add one zone-aware baseline helper
   that every baseline reader calls. Per-zone Home/Sleep/Away/Vacation heat AND cool, blank = inherit the house
   value. This covers S10, the arrester reference, the startup audit, pre-arrival / banking returns, the ecobee
   `effective_range` and the display sensor, all through one site. Wiring `PresetOverride.heat_low/heat_high` through
   `resolve_range` would reach only S10 and needs a producer that does not exist. I push back on that framing in §3.2.
3. **Tier 3**, built as two sequenced builds under this one plan. Build 1 (ecobee hold style) can ship alone and puts
   Upstairs and Downstairs on exactly Omonele's numbers. Build 2 (per-zone ranges) fixes Master Suite.
4. **Config-first answer: no config path exists.** Verified by tonight's apply log (`PLANNING_wigton_hvac_enable.md`
   "Apply log"). The only non-code path is editing the units' comfort settings in the ecobee app, which the operator
   ruled out (portability; the ecobee cloud integration is not loaded at Wigton).

---

## 1. Institutional context verified

### 1a. Docs read
| Doc | How | Relevance |
|---|---|---|
| `docs/Coordinator/HVAC_ARCHITECTURE_STATE_OF_PLAY.md` | complete | §4.1 funnels/adapter, W1-C P2 + option C notes, Batch C S10, §5b ecobee facts, §9e gates, §10 ledger |
| `docs/planning/PLANNING_hvac_w1c_p2_ecobee.md` | §0-§1, REV 4 (A-C.9) in full, outline of the rest | option B (REV 3) vs option C (REV 4); REV 4-A operator ruling 2026-10-05 is what this plan overturns for the default |
| `docs/planning/PLANNING_wigton_hvac_enable.md` | complete, incl. plan review R1-R8 and the 2026-12-21 apply log | live failure, root cause `hvac_strategy.py:2045-2049`, review R1 (per-zone must cover heat AND cool and every baseline reader), R2 (hold action / schedule) |
| Card DPM-PER-ZONE-HEAT-1 (`kanban.data.yaml:1021`) | full body | `smallest_change_2026_12_20`, `finding_2026-12-21_half_built` |

### 1b. Code read (file:line on `develop` @ `f4f01ee0d`)
| Code | What it does today |
|---|---|
| `hvac_strategy.py:1167-1217` `EcobeeHomeKitStrategy` | Branch S default, Branch R on composition / freeze / vacation≠away / unmapped / no select |
| `hvac_strategy.py:1253-1276` `_baseline_wire`, `_stored`, `effective_range` | baseline comes from `_CTX.baseline(preset)`: house-wide, no zone or entity input |
| `hvac_strategy.py:1343-1372` `_branch_for` | the ladder that picks S whenever nothing is stored |
| `hvac_strategy.py:1375-1430` `preset_of` | never-held fallback matches legs against `effective_range` of each preset (`:1424-1428`) |
| `hvac_strategy.py:1556-1608` `hold_needs_reassert` | R1 branch≠held.mode, R2, R3 legs left effective range, R4 settled deviation (select only) |
| `hvac_strategy.py:1610-1643` `reference_setpoints` | range → held legs; settled select → `settled`; unsettled select → `_CTX.baseline(label)`; other preset → `effective_range` |
| `hvac_strategy.py:1841-1918` `hold_preset`, `:1920-1960` `pin_preset` | Branch S / R command paths; R path has the mode precondition + min-gap guard via `wire_range` (`:1221-1240`) |
| `hvac_strategy.py:2002-2010` `preset_range_original`, `:2020-2080` `set_preset_range` | the baseline-equal DELETE at `:2049-2050` is the live root cause |
| `hvac.py:389-418` `_arrester_reference` | house `get_seasonal_setpoints(target, season)` → adapter `reference_setpoints` |
| `hvac.py:419-432` `set_adapter_context(baseline=self._preset_manager.get_seasonal_setpoints, ...)` | the adapter's only baseline source |
| `hvac.py:4640-4668` `_s10_desired` | low = house `base_heat`; high = `resolve_range(...).cool_high` |
| `hvac.py:7580-7589` `_w1c_min_delta_f` | the per-thermostat lookup pattern (ZoneState field, entity → zone) this plan reuses |
| `hvac_override.py:2619-2700` `async_startup_audit` | computes ONE house `get_seasonal_setpoints` before the zone loop (`:2623`), then per-zone `reference_setpoints` |
| `hvac_predict.py:1033-1071` `_resolve_baseline_range(zone_id)` | takes `zone_id` but ignores it; returns the house (heat, cool) |
| `hvac_preset.py:126-175` `get_seasonal_setpoints` | CM options overlay on `SEASONAL_DEFAULTS`; returns (cool, heat) (Bug Class #49 order) |
| `hvac_zones.py:46-60` `_min_delta_from`, `:218`, `:575-610`, `:678` | how a Zone → Thermostat field reaches `ZoneState` (merge = max across ZM zones on one thermostat) |
| `config_flow.py:1320-1330` `MIRROR_KEYS_ZONE_HVAC`; `:3945` `_auto_mirror_to_siblings`; `:12145-12245` min-gap field | the Zone → Thermostat step and its mirroring |
| `config_flow.py:8657-8960` `async_step_hvac_baseline_presets` | house baseline editor: bounds + validators to reuse |
| `preset_overrides.py:41-84`, `:157-202` | `heat_low/heat_high` reserved; `resolve_range` resolves the two `cool_*` fields only; its `cool_low` input is, at the S10 call site, the HEAT setpoint |
| `sensor.py:11672` | display: `ura_active_preset_overrides` resolves against the house baseline |
| `dynamic_preset.py:877-901` | DPM reads the house `home` baseline for its weather buckets |

### 1c. Prior-art scan: REUSE or BUILD, per piece
Greps run (2026-12-21) over `const.py`, `domain_coordinators/hvac_const.py`, `config_flow.py`, `options_flow.py`,
`sensor.py`, `number.py`, `select.py`, `switch.py`, `domain_coordinators/*.py`, `docs/planning/*`:
`zone_baseline|per_zone_baseline|hvac_zone_.*_heat|zone_preset_range` → no hits (only `weather_manager.py:665`, a
comment about a retired `_get_zone_baseline_high`). `get_seasonal_setpoints|_resolve_baseline_range|_CTX.baseline|
reference_setpoints(` → the reader list in §4. `SEASONAL_DEFAULTS|_BASELINE_CONF_MAP|hvac_baseline_` → only
`hvac_preset.py` and the CM baseline editor. `hold_style|ecobee_.*style|always_range` → no hits.

| Piece | Verdict | Where |
|---|---|---|
| Range hold on an ecobee (write URA's numbers, guards, min gap, mode precondition, `held` stamp-before-wire) | **REUSE** Branch R / option B | `hvac_strategy.py:1885-1918`, `:1948-1960`, `wire_range :1221` |
| Comfort select hold | **KEEP** behind the new opt-in knob (not deleted: KEEP+DOCUMENT) | `_hold_select`, `emit_select_comfort` |
| Choosing the branch | **EXTEND** `_branch_for` (one new first-rung read) | `:1343` |
| Per-thermostat config read | **REUSE** the `thermostat_min_delta_f` pattern (Zone → Thermostat field → mirrored → `ZoneState` field → entity → zone lookup) | `hvac_zones.py:218/580/607/678`, `hvac.py:7580`, `config_flow.py:1328` |
| House Seasonal Baselines | **REUSE** unchanged; the per-zone value overlays them | `hvac_preset.py:126` |
| Zone-aware baseline | **BUILD** one helper `HVACCoordinator.zone_baseline(zone_id, preset, season=None)` → (cool, heat) | NEW: nothing equivalent (grep above); `_resolve_baseline_range` already takes `zone_id` and ignores it |
| Adapter baseline input | **EXTEND** `set_adapter_context(baseline=...)`: the callable gains an `entity_id` kwarg | `hvac.py:427`, `hvac_strategy.py:1255`, `:1638` |
| Per-zone range in `PresetOverride.heat_low/heat_high` + `resolve_range` | **NOT BUILT** (reason §3.2); fields stay reserved, docstring updated (KEEP+DOCUMENT) | `preset_overrides.py:50-51` |
| Per-zone form fields | **BUILD** 8 optional fields in a collapsed section of Zone → Thermostat, mirrored | NEW; validators REUSED from `async_step_hvac_baseline_presets` |
| Trip-wire on the invariant | **EXTEND** the existing ecobee Repair machinery (`_raise_repair` / `_clear_repair`, the `ECOBEE_HEAT_COOL_STUCK_TICKS` counter pattern) | `hvac_strategy.py:1652-1690` |
| Persistence | **REUSE** `__w1c_adapter` unchanged (schema 2). Per-zone ranges are config, not runtime state | §4.2a / header W1-C P2 |

### 1d. Memory bodies pulled
`feedback_thermostat_brand_layer_is_thin_command_adapter` (the adapter only commands/reads/classifies; features are
not brand-gated), `feedback_portability_imperative`, `reference_hvac_state_of_play`, `feedback_marginal_benefit_pushback`,
`feedback_extend_existing_never_rebuild`, `feedback_no_shadow_mode_day1_correct`, `feedback_coincidental_equality_masks_concept_split`
(the root cause is exactly this: "device comfort == URA baseline" was coincidental at design time).

---

## 2. What failed, mechanism (code-verified)

1. `hold_preset` → `_branch_for` (`:1343`): no stored range for (entity, preset, season) → Branch S → `select_option home`.
   The unit holds its OWN comfort numbers (Upstairs 70/75, Master Suite 70/75, Downstairs 72/77).
2. S10 (`_s10_desired`, DPM off) returns the house baseline → ecobee `set_preset_range` (`:2045-2050`) sees
   `want == _baseline_wire(...)` → deletes the entry → still Branch S. `preset_range_by_zone` stays empty.
3. `preset_of` reads the select label (echo window, then "settled" legs within 0.5 °F) → `home`. S1 sees "reads target"
   → `hold_needs_reassert` → R1-R4 all False → skip. **URA believes it holds Home while the unit runs 70/75.**
4. `reference_setpoints` returns `settled` (70/75) → the arrester would measure a wall change against the DEVICE
   numbers, not URA's. A person moving Upstairs to 72/77 (URA's own number) would be booked as a ~2 °F override and
   reverted to 70/75.

The design premise (REV 4-A, "numbers live on the device") holds only when device comfort == URA baseline. That is the
C40 correction.

---

## 3. Design decisions and the marginal-benefit check

### 3.1 ecobee hold correctness: three options

| Option | What it does | Ingredients (risk) | What it buys over A |
|---|---|---|---|
| **A. Always hold a range** (recommended) | `_branch_for` returns R unless the thermostat opts into comfort select | None new. The option B path shipped and was reviewed; the change is one ladder rung plus a knob read | — |
| B. Select, read back, upgrade | select; at the end of the 180 s echo window compare `settled` to `effective_range`; if they differ, write a range | a state-machine × time seam (echo TTL, lazy settle, `_settle_obs`), two writes per hold when the numbers differ (always, at Wigton), a new upgrade path inside `preset_of`/`hold_needs_reassert`, and a ≤ 3 min window per preset change on the wrong numbers (Upstairs read 75 °F against a 75 cool leg tonight, so that window can start cooling in winter) | the unit display says "Home" instead of "Holding 72-77", in the case where device comfort already equals URA's numbers |
| C. Learn each preset's device legs | persist the observed comfort legs per (entity, preset, season); select when they equal URA's numbers, else range | everything in B, plus a persisted learned table that goes stale whenever someone edits a comfort in the app (no change event over HomeKit), plus a first-use learning select per preset per season | same as B |

**Verdict: A.** B and C buy only a display label. They add the exact ingredient class (a timed seam on a state
machine) behind the two worst recent bug families. They still end in a range hold at Wigton, and they keep a correctness
window where the unit runs the wrong numbers. **Parked, not deleted:** B is recorded here with its revival trigger:
"an operator asks for the ecobee display to show the comfort name AND the comfort numbers can be written (Branch D,
`VENDOR_ECOBEE_*` number entities) on that unit". Branch D makes B unnecessary, because URA could write the comfort
numbers and then select.

**Opt-in kept.** The REV 4-A ruling (comfort select, numbers on the device) stays available per thermostat for a house
that wants it. The new knob `hvac_thermostat_hold_style` (below) defaults to `range`. This flips the 2026-10-05 default, an
operator ruling, so this plan asks the operator to confirm it (Decision O1).

### 3.2 Per-zone ranges: baseline layer, not the override engine

The card says "wire `heat_low/heat_high` through `resolve_range`, S10, the ecobee `effective_range` and every baseline
reader". Decomposed:

- `resolve_range` is called from exactly two places: `_s10_desired` (`hvac.py:4661`) and the display sensor
  (`sensor.py:11680`). The arrester reference, startup audit, pre-arrival / banking returns and the ecobee
  `effective_range` never call it. So "wire through resolve_range" reaches S10 only, and the other readers would each
  need their own override lookup: N sites, the Bug Class #53 shape.
- `heat_low/heat_high` has no producer: DPM emits cool only, and guest mode is not wired. A static per-zone operator
  value is not an override with a priority. It is a different BASELINE for that zone.
- Under 3.1 A, an ecobee holds `effective_range` = stored S10 range, else baseline. If the baseline is zone-aware, Master
  Suite holds 71/76 with no S10 involvement at all.

**Verdict:** one zone-aware baseline helper. Every baseline reader calls it. S10 composes DPM `cool_high` on top of it,
unchanged. `heat_low/heat_high` stay reserved, with a docstring pointer to this plan (revival trigger: a producer that
emits a per-zone HEAT opinion, e.g. a weather-bucket heat offset). The plan-review HIGH on the arrester reference is met
by construction: `_arrester_reference` and the startup audit read the helper.

### 3.3 Where the per-zone value lives
Zone → Thermostat step (ZM zone options), collapsed section "Zone comfort ranges (optional)", mirrored to every ZM zone
on the same thermostat through `MIRROR_KEYS_ZONE_HVAC`, the same path as the min gap. HVAC zone == thermostat. One
thermostat fans out to several house zones (architecture map), so the value is per thermostat, and the mirror keeps the
ZM siblings equal.

Season: **not seasonal** (Decision O3). A blank field inherits the house Seasonal Baseline for the current season, so a
zone that sets only Sleep still follows the seasons for Home/Away. Omonele's list is not seasonal; 8 fields per zone is
the parsimony limit (24 would be one per season).

---

## 4. Producer and consumer checks

### 4.1 Value 1: the ecobee hold branch (`_branch_for` result)
**Producer.** `_branch_for(hass, entity, preset)`. Inputs: `_ctx_freeze()`, `_stored(...)`, the vacation rule, the
mapping, `_select_entity`. New first input: the thermostat's hold style. Dependency health: the select entity resolves
via the registry (`translation_key`), fine. `_stored` was the input that never fired at Wigton.

**Fire check (tonight).** Branch S fired 3 times (18:54:51, one select per unit). Branch R fired 0 times. S10
`set_preset_range` fired on 0 entities (`preset_range_by_zone` empty). Source: the apply log.

**Consumers (call sites).** `hold_preset` (`:1858`, S1), `pin_preset` (`:1936`, every non-S1 preset write: S4 revert,
S7 nudge restore, A10 auto-return, S11/S13 returns, egress resume, boot audit), `set_preset_range` (`:2058`, S10),
`hold_needs_reassert` (`:1577`, S1 skip check). Read-only consumers: `preset_of` reads `held.mode` (written by the
branch). All four are trust decisions (they choose a wire write).

**Forward trace.** Branch → which funnel (`emit_select_comfort` vs `emit_set_temperature`) → legs on the device → the
arrester's reference (`reference_setpoints`, `held`) → whether a wall change is booked and against what. Under A, the
arrester measures against `held.lo/hi` = URA's numbers. That is the "books a person's wall change correctly" criterion.

### 4.2 Value 2: the zone baseline (cool, heat) for (zone, preset, season)
**Producer (new helper).** `zone_baseline(zone_id, preset, season=None)`: for each leg, the zone's per-zone value for
that preset if both legs are set, else `get_seasonal_setpoints(preset, season)` for that leg (both or neither: the form
enforces pairs). Dependencies: CM options (healthy, read live tonight); the ZM zone options merged into `ZoneState`
(healthy: the min-gap field rides the same path). Cross-check against external truth: the live legs on the unit after a
hold (Live criteria).

**Consumers, all trust decisions unless noted. Every one changes from the house call to the zone helper (§5):**

| # | Site | Reads it for |
|---|---|---|
| C1 | `hvac.py:403` `_arrester_reference` | the arrester's delta reference (Carrier/Generic directly; ecobee via `reference_setpoints`) |
| C2 | `hvac_override.py:2623` startup audit | boot revert decision; moves INSIDE the zone loop |
| C3 | `hvac.py:4650` `_s10_desired` | S10 desired range (Carrier profile edit; ecobee store) |
| C4 | `hvac_predict.py:1061` `_resolve_baseline_range(zone_id)` | pre-cool / pre-heat arrival legs, banking release values, F8/F9 (callers `:626`, `:771`, `:1123`, `:1419`, `:1459`, `:1744`) |
| C5 | `hvac_strategy.py:1255` `_baseline_wire` (via `_CTX.baseline`) | ecobee `effective_range`, `preset_range_original`, the baseline-equal delete, the vacation rung |
| C6 | `hvac_strategy.py:1638` `reference_setpoints` unsettled-select branch | arrester reference while a select is mid-settle (opt-in style only) |
| C7 | `sensor.py:11672` | DISPLAY: `ura_active_preset_overrides` resolved ranges |
| C8 | `dynamic_preset.py:901` | DPM weather-bucket anchor: **stays house-level** (non-goal N3; DPM is a house weather offset, Madrone-only) |

---

## 5. Emission / decision-site enumeration

Re-run independently at plan review (the list is a hypothesis). Greps:
`get_seasonal_setpoints(`, `_resolve_baseline_range(`, `_CTX.baseline`, `_baseline_wire(`, `effective_range(`,
`_branch_for(`, `reference_setpoints(`, `SEASONAL_DEFAULTS`.

| Site | Change |
|---|---|
| E1 `hvac_strategy._branch_for` | first rung after freeze: hold style `range` → `HELD_RANGE`. `select` → today's ladder verbatim |
| E2 `hvac_strategy._baseline_wire(entity, preset)` | `_CTX.baseline(preset, entity_id=entity)` |
| E3 `hvac_strategy.reference_setpoints` (`:1638`) | same entity-aware call |
| E4 `hvac_strategy.set_preset_range` (`:2049`) | unchanged code; behaviour follows E2 (the delete compares to the ZONE baseline) |
| E5 `hvac.set_adapter_context(baseline=...)` | pass `self._w1c_baseline_for(preset, season=None, entity_id=None)` → entity → zone → `zone_baseline` |
| E6 `hvac._arrester_reference` | `zone_baseline(zone_id, target, season)` |
| E7 `hvac._s10_desired` | `zone_baseline(zone_id, preset)` |
| E8 `hvac_override.async_startup_audit` | per-zone expected setpoints from the registered `_baseline_resolver(zone_id, target_preset)` inside the loop; no house value outside it |
| E9 `hvac_predict._resolve_baseline_range` | `zone_baseline(zone_id, target_preset)` via the coordinator |
| E10 `sensor.py:11672` | `zone_baseline(zone_id, target_preset)` (display) |
| E11 hold-style read | `_ctx_hold_style(entity)` from a new context callable `hold_style=self._w1c_hold_style` (same shape as `min_delta_f`) |
| E12 Carrier/Generic `reference_setpoints` | unchanged (return the passed baseline); the caller now passes the zone baseline |

The builder runs one AST/grep lint: outside `hvac_preset.py` and the helper, no `get_seasonal_setpoints(` call in
`domain_coordinators/hvac*.py` or `sensor.py` except C8 (allow-listed with a reason). Pattern:
`test_hvac_w1c_p1_profile_contract.py`. This is the Bug Class #53 fence.

---

## 6. Falsifiable invariants (reviewer D breaks these)

**INV-EH (ecobee hold).** Take an ecobee zone with hold style `range` (default), a readable live mode `heat_cool`, and
an S1 target preset P. Assume no §9e gate is active on the zone (person-protected hold, arrester grace/compromise,
arrester disabled, live borrow), freeze off, and no egress pause. Then within **2 full S1 ticks** the unit's
`(target_temp_low, target_temp_high)` equals `wire_range(*zone_baseline_or_stored(P))` within 0.5 °F, **whatever the
device comfort settings are**. It is broken if any reachable path leaves the legs on the device's comfort numbers. That
includes a rehydrated select-mode `held` from tonight, a pin from S4/S7/S11/S13/egress/boot audit, and the vacation rung.

**INV-ZB (zone baseline, single source).** Take a zone with per-zone values for preset P. Every reader C1-C7 measures,
writes or displays P for that zone with those values. With no per-zone values, every reader returns exactly what it
returns today. It is broken by any reader that reaches `get_seasonal_setpoints` directly (except C8), or by one that
passes the house pair for a configured zone. Example: the startup audit computing one pair before the loop.

**INV-AR (arrester reference).** On an ecobee range-held zone, `reference_setpoints(entity, P)` returns the HELD legs,
which equal INV-EH's numbers. A person's wall change of d °F on one leg is booked with `delta_f = d` against those numbers,
never against the device comfort.

**INV-C (Carrier byte-identical).** With no per-zone fields set, every Carrier write, reference and ledger row is
unchanged: the 168 W1-C P1 goldens (`quality/tests/golden/w1c_p1_goldens.json`) plus the Batch C and option C suites
pass unmodified. Hold style is ignored by Carrier/Generic (the knob is read only inside `EcobeeHomeKitStrategy`).

**INV-GAP.** No wire range ever has `high − low` below the thermostat's min gap. Clamp before stamp: `held` stores the
post-`wire_range` values (existing order, `:1885-1918`). A per-zone pair narrower than the gap is rejected by the form.
A stored one (hand-edited) is widened cool-up by `wire_range`, with one INFO.

---

## 7. Deliverables

### D0: Measure before build (read-only, gates the D3 trip-wire shape and Decision O2)
One-shot recorder probe `scripts/probes/ecobee_wigton_hold_probe.py` over the three Wigton climate entities, 14 days:
(a) every change of `hvac_mode` / `temperature` / `target_temp_low/high`, tagged by local clock time; (b) changes on
2+ days at the same local minute ±2 = schedule steps; (c) whether a change follows a known HA write within 10 s (URA /
supervised writes) or not. Report in this plan.
- **Go/no-go:** schedule steps found → the units still run their own schedules → O2 (hold action / schedule off) is a
  precondition for turning the arrester ON (review R2 of the Wigton plan), and D3's trip-wire must classify both-legs
  changes. None found → D3 as written.
- **Live:** none (offline).

### D1: ecobee hold style (Build 1)
- New const `CONF_HVAC_THERMOSTAT_HOLD_STYLE = "hvac_thermostat_hold_style"`, values `range` (default) / `select`,
  `hvac_const.py` next to `CONF_HVAC_THERMOSTAT_MIN_DELTA_F`. Zone → Thermostat step, collapsed `advanced` section, selector
  (label "ecobee hold", options "Hold URA's numbers" / "Use the thermostat's comfort settings"). Added to
  `MIRROR_KEYS_ZONE_HVAC`. `ZoneState.thermostat_hold_style`; on a ZM-sibling merge disagreement → `range` + one INFO.
- Context callable `hold_style` (E11); `_branch_for` rung (E1).
- Migration: none. A rehydrated `held` with `mode=select` + style `range` → `hold_needs_reassert` R1 True → one range
  hold on the first full tick (existing code path; pin a test on it).
- `hold_needs_reassert` R4, the `thermostat_hold_action_not_set` Repair and `_settle_obs` are unreachable under `range`.
  They are kept for `select` (KEEP+DOCUMENT comment).

**Acceptance**
- **Verify:** style `range`, no stored composition, device comfort 70/75, baseline 72/77 → `hold_preset(home)` writes
  one `emit_set_temperature` 72/77, zero `select.select_option`; `held = (home, range, 72, 77)`.
  Discriminates: under the bug the ledger shows one `select.select_option` row and no `set_temperature`.
- **Verify:** style `select` → today's ladder byte-identical (all option C tests unchanged).
- **Verify:** rehydrated select `held` + style `range` → R1 → range write on tick 1. Mode `heat` → DEFERRED, B1 sets
  heat_cool, range lands by tick 2 (INV-EH's N=2).
- **Verify:** every `pin_preset` caller (S4, S7, A10, S11, S13 return, egress resume, S9) writes a range on a style-`range`
  ecobee (parametrized over sites).
- **Test:** `test_ecobee_hold_style.py::{test_range_default_writes_numbers_not_select, test_select_style_byte_identical,
  test_rehydrated_select_held_upgrades_to_range, test_pin_sites_range_under_range_style, test_vacation_rung_range_style,
  test_carrier_ignores_hold_style}`. Mutation anchor: delete the E1 rung → the first test goes RED.
- **Live (Wigton):** §9 L1-L3.

### D2: zone baseline helper + per-zone fields (Build 2)
- 8 optional fields `hvac_zone_range_<home|sleep|away|vacation>_<heat|cool>` (Zone → Thermostat, collapsed section
  "Zone comfort ranges (optional)", help: "Blank = the house Seasonal Baseline. Applies in every season. On Bryant/Carrier
  the thermostat holds these only when the zone is in Custom Preset Ranges."). Validators reused from the house baseline
  editor: bounds, `cool − heat ≥` the thermostat's min gap, both legs or neither per preset. Mirrored.
- `ZoneState.preset_ranges: dict[str, tuple[float, float]]` (preset → (cool, heat)), filled where `thermostat_min_delta_f`
  is (`hvac_zones.py:580/607/678`). On a ZM-sibling disagreement: empty (house values) + one WARNING per (thermostat,
  value set).
- `HVACCoordinator.zone_baseline(zone_id, preset, season=None) -> (cool, heat) | None` (Bug Class #49 order kept);
  `_w1c_baseline_for(preset, season=None, entity_id=None)` for the adapter context.
- Sites E2-E10 switched; lint from §5.
- `preset_overrides.py:50-51` docstring: "reserved; per-zone static ranges live in the zone baseline (see
  PLANNING_ecobee_hold_and_per_zone_heat.md §3.2)".

**Acceptance**
- **Verify:** Master Suite per-zone Home 71/76 on a style-`range` ecobee → held 71/76; Upstairs (no per-zone) → house 72/77.
- **Verify:** a wall change on Master Suite to 73/76 → `override_detected` `delta_f` 2.0 (against 71). Discriminates:
  measured against the house baseline it reads 1.0; against device comfort, 3.0.
- **Verify:** startup audit with two zones, different per-zone values → each zone's delta against its own pair.
- **Verify:** pre-arrival pre-heat on a per-zone zone uses the per-zone heat + 2 (`_execute_zone_pre_heat_arrival`).
- **Verify:** Carrier zone, per-zone set, in the S10 rollout → `set_activity_setpoint` with the per-zone pair. Not in the
  rollout → no S10 write; the arrester reference is the per-zone pair (documented consequence, O4).
- **Verify (INV-C):** goldens + Batch C + option C + pre-arrival suites pass unmodified with no per-zone fields.
- **Test:** `test_hvac_zone_baseline.py::{test_unset_is_house_baseline_all_readers, test_zone_values_reach_every_reader
  (parametrized C1-C7), test_startup_audit_per_zone, test_sibling_disagreement_falls_back, test_form_rejects_gap_below_min,
  test_form_pairs_both_or_neither}`; lint `test_hvac_zone_baseline_lint.py`. Mutation anchors: revert each of E6, E7, E8,
  E9, E2 one at a time → a named parametrized case goes RED (framing C).
- **Live:** §9 L4-L6.

### D3: invariant trip-wire (ships with Build 1)
An ecobee zone whose S1 target is P, with no §9e gate, mode readable, heat_cool reached, freeze off and no egress pause,
but whose `preset_of != P` for `ECOBEE_HOLD_MISMATCH_TICKS` consecutive FULL ticks → one Repair `thermostat_not_holding`
(issue id per entity) + one HIGH NM per entity per local day. Cleared on the first tick where `preset_of == P`. This
catches a unit that silently rewrites URA's range (schedule step, hold expiry, rejected write) when the arrester is OFF or
the change was booked and then lost. Shape gated by D0.
- **Test:** `test_ecobee_hold_style.py::{test_mismatch_tripwire_raises_after_n_full_ticks, test_tripwire_quiet_under_gate,
  test_tripwire_clears}`.
- **Live:** no `thermostat_not_holding` Repair at Wigton 24 h after re-enable (a one-shot read at disposition, not a soak).

### D4: docs (same commits)
STATE_OF_PLAY header entries per build; §4.1 adapter row; §5b row "option C default" → "range default, select opt-in";
§10 C40/C41 (added with THIS plan); `PLANNING_wigton_hvac_enable.md` §3 banner pointing at C40; card updates.

---

## 8. Knobs (numbers get knobs)

| Knob | Rung | Default | Why this rung | Kill-switch semantics |
|---|---|---|---|---|
| `hvac_thermostat_hold_style` | 2 (Zone → Thermostat, Advanced, mirrored) | `range` | a property of the installation, set once | `select` = exact option C behaviour (the back-out) |
| `hvac_zone_range_<preset>_<heat\|cool>` × 8 | 2 (Zone → Thermostat section, mirrored) | blank | per-deployment comfort, set rarely | blank = house baseline (byte-identical) |
| `ECOBEE_HOLD_MISMATCH_TICKS` | 1 (`hvac_const.py`) | 3 | a detection threshold; should change only with review | 0 = trip-wire off |
| INV-EH N = 2 full ticks | not a knob: it is a property (B1 tick then hold tick) of `HVAC_DECISION_TICK` | — | — | — |

No other new numbers. Range tolerance (`ECOBEE_RANGE_TOLERANCE_F`), min gap and echo TTL are reused.

---

## 9. Live acceptance (Wigton; feeds the post-deploy validation table)

Re-enable order (operator executes or approves; no restart while the house sleeps): set Master Suite per-zone values
(Home 71/76, Sleep 69/74, Away 67/77, Vacation 67/77), hold style default; observation OFF, switch 00 ON; arrester ON per
O2.

| # | Check (one-shot read) | Pass | Discriminates against |
|---|---|---|---|
| L1 | 3 climate states ≤ 10 min after enable, house Home | Downstairs 72/77, Upstairs 72/77, Master Suite 71/76 (after Build 2; 72/77 after Build 1 alone), all `heat_cool` | the bug: Upstairs/Master 70/75, select names `home` |
| L2 | `climate_write` rows since enable | per unit: B1 `set_hvac_mode`, then `set_temperature` (site S1); zero `select.select_option` | Branch S still live |
| L3 | at house Sleep + 15 min | Downstairs/Upstairs 71/76; Master Suite 69/74 | Sleep entering on device comfort |
| L4 | `sensor.ura_active_preset_overrides` / zone status | Master Suite shows the per-zone pair | display still on house values |
| L5 | a person turns the Master Suite dial (supervised, or the first organic change) | one `override_detected` with `delta_f` against 71/76 (or 69/74); then, if the person is not immune, compromise or revert to the per-zone pair. Omonele is immune (`person.omonele`) → her change stands under gate (a/b), the row still books the delta | reference = device comfort or house pair |
| L6 | 24 h after enable | no `thermostat_not_holding`, no `thermostat_heat_cool_not_reached` Repair | schedule fights (D0) |

Madrone: one-shot read after deploy: zone 1-3 `climate_write` rows in the first hour have the same shape as the
previous day's same hour (no per-zone fields set → no change).

---

## 10. Non-goals
- N1 Branch D (writing ecobee comfort numbers through `number` entities): still parked; Wigton exposes none.
- N2 Option 3.1 B/C (select-then-upgrade, learned legs): parked with the revival trigger in §3.1.
- N3 DPM per-zone: DPM stays house-anchored (C8); no heat opinion from DPM.
- N4 `PresetOverride.heat_low/heat_high` wiring (§3.2).
- N5 Seasonal per-zone values (O3 default: non-seasonal).
- N6 Changing B1 (heat_cool enforcer), the §9e gates, borrow code or the five funnels.
- N7 Fixing the Carrier + CPR arrester reference gap (carded in W1-C P2 fix-up). This plan does not widen it with
  per-zone values unset. With per-zone set, O4 covers it.
- N8 The Wigton dashboard generator (separate Tier-1 item in the Wigton plan).

---

## 11. Tier

**Tier 3.** Triggers: (1) a value threaded through a shared primitive consumed by many decision sites (the baseline:
C1-C7, failure mode one missed site, Bug Class #53); (2) `_branch_for` changes the command path of every ecobee preset
write (S1 + 7 pin sites + S10), flagged delicate by the previous planner; (3) HVAC control with comfort impact at a
second house. Plan: TWO plan reviews (completeness re-enumeration of §5 + adversarial build-prediction) plus framing G
(goal fidelity: does Master Suite get 71/76 and 69/74 with nobody touching the units). Build: `ura-super-builder`, two
builds. Reviews A/B/C (mutation per E-site)/D (breaks INV-EH/ZB/AR across legal configs: style × per-zone × freeze ×
vacation≠away × rehydrated held × CPR on/off × Carrier/ecobee). The orchestrator re-greps E1-E12 and re-runs one
mutation. Operator checkpoint before each deploy. Build 1 alone is Tier 2-DB-sized, but it ships under this plan's
Tier 3 review set because it flips an operator ruling.

---

## 12. Open decisions (my default in bold)

- **O1** Flip the ecobee default from comfort select (ruling 2026-10-05) to range hold, with select as a per-thermostat
  opt-in. **Default: yes, flip** (the operator's 12-21 words + portability).
- **O2** Hold Action / schedule on the Wigton units (Wigton review R2). **Default: arrester ON only after D0 shows no
  schedule steps or the account holder turns schedules off in the ecobee app.** Until then the arrester stays OFF and the
  D3 trip-wire watches. Under a range hold a schedule step is reclaimed by S1 on the next tick, with no person involved.
- **O3** Per-zone values seasonal or not. **Default: not seasonal** (8 fields; blank inherits the seasonal house value).
- **O4** Carrier zone with per-zone values outside the S10 rollout: arrester measures against the per-zone pair while the
  device holds its own profile. **Default: allow, with help text; form warning when a Carrier zone sets per-zone values and
  is not in the rollout.**
- **O5** Switch 01 / rollout at Wigton once Build 1 ships: S10 becomes a no-op on ecobee with DPM off. **Default: leave
  rollout empty at Wigton** (fewer moving parts).
- **O6** Build order. **Default: Build 1 + D3 first (Upstairs/Downstairs exact), Build 2 next.**

---


### Operator rulings applied by the orchestrator (2026-12-21, from earlier operator answers)
- **O1 YES, O3-O6 defaults taken.** Operator: "Do it without her. Ura manages thermostats" and "stop asking me silly questions"; the defaults follow that.
- **O2 overridden:** the operator already answered this one: "Trust it, watch the arrester" (asked whether to trust Omonele's "Done" on Hold Action/schedule off). So the arrester goes ON at re-enable; D0 runs before re-enable as evidence, and if D0 or the arrester's own ledger shows ecobee schedule steps booked as overrides, that is the signal to ask her. D0 does not gate the arrester.

## 13. Plan Completion Tracking (filled at cycle close)

| Item | Status | If not done: why, and where it is tracked |
|---|---|---|
| D0 probe | | |
| D1 hold style | | |
| D2 zone baseline + fields | | |
| D3 trip-wire | | |
| D4 docs (STATE_OF_PLAY, Wigton plan banner, card) | C40/C41 added with this plan | |
| Live L1-L6 + Madrone read | | |
