# ecobee holds URA's numbers + per-zone comfort ranges (DPM-PER-ZONE-HEAT-1)

Status: PLAN, revised after two plan reviews (completeness + build-prediction, both FIX-PLAN) and the orchestrator's
rulings of 2026-12-21. Not built. Cards: DPM-PER-ZONE-HEAT-1 (rescoped), WIGTON-URA-REENABLE-1 (Stage 3, blocked on
this). Planner: ura-planner.

I read `docs/Coordinator/HVAC_ARCHITECTURE_STATE_OF_PLAY.md` completely before writing anything: the header entries,
§4.1, the W1-C P2 / option C notes, Batch C S10, §5b, §9e and §10 C1-C41. I re-assert no §10 claim. §10 C40 and C41 were
added with the first draft of this plan.

Paths: `hvac*.py`, `dynamic_preset.py`, `energy_const.py` and `preset_overrides.py` are under
`custom_components/universal_room_automation/domain_coordinators/`. `config_flow.py`, `sensor.py`, `strings.json` and
`translations/en.json` are under `custom_components/universal_room_automation/`.

## Operator rulings (verbatim)

- 2026-12-21: "Do it without her. Ura manages thermostats and actually has an arrester to manage changes. We should use
  that."
- 2026-12-21: "I thought we built this already ?" (about per-zone heat)
- Standing: portability is imperative. Nobody should have to edit thermostat comfort settings by hand for URA to hold the
  right numbers.
- 2026-10-05 (REV 4-A of `PLANNING_hvac_w1c_p2_ecobee.md`, flipped by this plan's O1 as the default but kept as an
  opt-in): "Normally URA SELECTS the ecobee comfort setting (Current Mode home/sleep/away) and the ecobee runs its own
  comfort numbers ... Only when DPM or Custom Preset Ranges changes preset P's numbers does URA hold P's range directly."
- Orchestrator rulings 2026-12-21 (this revision):
  - A per-zone pair for preset P forces Branch R, whatever the hold style.
  - DPM anchors on the zone baseline if that is contained (it is, §3.3).
  - The D3 trip-wire counts any `preset_of != P`, and D0 gates nothing.

---

## 0. Bottom line

1. **ecobee holds a range by default (Branch R).** Option B shipped and was Tier-3 reviewed in v5.103.40, and it is still
   the Branch R code. The change is two rungs in `_branch_for` plus one per-thermostat knob, `hvac_thermostat_hold_style`
   (default `range`). The knob keeps option C (comfort select) as an opt-in. A per-zone pair forces Branch R even under
   `select`, because the device cannot carry it.
2. **Per-zone comfort ranges are a zone BASELINE**, not an override-engine source. One helper is read by every baseline
   consumer: S10, the arrester reference, the startup audit, pre-arrival/banking, the ecobee `effective_range`, the zone
   status display, and DPM's anchor. Home/Sleep/Away/Vacation, heat and cool; blank means the house value.
3. **Tier 3.** Two builds under this plan:
   - Build 1: hold style plus the trip-wire. Upstairs and Downstairs then hold Omonele's numbers.
   - Build 2: fields, helper and every reader switched, all in one build. Master Suite then holds its own numbers.
4. **Config-first: no config path exists.** Tonight's apply log proves it (`docs/planning/PLANNING_wigton_hvac_enable.md`,
   "Apply log"). The only non-code path is editing the units' comfort settings in the ecobee app, which the operator
   ruled out.

---

## 1. Institutional context verified

### 1a. Docs read
| Doc | How | Relevance |
|---|---|---|
| `docs/Coordinator/HVAC_ARCHITECTURE_STATE_OF_PLAY.md` | complete | adapter, funnels, S10, §5b, §9e gates, §10 ledger |
| `docs/planning/PLANNING_hvac_w1c_p2_ecobee.md` | §0-§1, REV 4 A-C.9 in full, outline of the rest | option B (REV 3) vs option C (REV 4) |
| `docs/planning/PLANNING_wigton_hvac_enable.md` | complete, incl. review R1-R8 and the 2026-12-21 apply log | live failure; R1 per-zone heat AND cool, every reader; R2 schedules |
| Card DPM-PER-ZONE-HEAT-1 (`docs/planning/kanban.data.yaml:1021`) | full body | scope history |
| The two plan reviews of this plan (2026-12-21) | findings via the orchestrator | §14 |

### 1b. Code read (`develop` @ `f4f01ee0d`)
| Code | Today |
|---|---|
| `hvac_strategy.py:1018-1030` `AdapterContext` | fields `hass`, `baseline(preset)`, `season`, `freeze_active`, `min_delta_f(entity)`, `on_change` |
| `hvac_strategy.py:1167-1217` `EcobeeHomeKitStrategy` | Branch S default, Branch R on composition/freeze/vacation≠away/unmapped/no select |
| `hvac_strategy.py:1221-1240` `wire_range(low, high)` | guards, whole degrees, min gap (heat kept, cool raised); returns (low=heat, high=cool) |
| `hvac_strategy.py:1253-1276` `_baseline_wire`, `_stored`, `effective_range` | baseline = `_CTX.baseline(preset)` → (cool, heat) → `wire_range(heat, cool)`; house-wide |
| `hvac_strategy.py:1343-1372` `_branch_for` | picks S whenever nothing is stored |
| `hvac_strategy.py:1375-1430` `preset_of` | never-held fallback: exactly one preset whose `effective_range` matches the legs (`:1424-1428`) |
| `hvac_strategy.py:1556-1608` `hold_needs_reassert` | R1 branch≠held.mode; R2; R3 legs left effective range; R4 settled deviation (select) |
| `hvac_strategy.py:1610-1643` `reference_setpoints` | range → held legs; settled select → `settled`; unsettled select → `_CTX.baseline(label)` (`:1638`) |
| `hvac_strategy.py:1652-1690` Repairs | `_raise_repair` / `_clear_repair`; `ECOBEE_HEAT_COOL_STUCK_TICKS` counter pattern |
| `hvac_strategy.py:1841-1960` `hold_preset` / `pin_preset` | S / R command paths |
| `hvac_strategy.py:2002-2080` `preset_range_original`, `set_preset_range` | **root cause: the baseline-equal delete at `:2049-2050`** |
| `hvac.py:389-418` `_arrester_reference` | house `get_seasonal_setpoints` → adapter `reference_setpoints` |
| `hvac.py:419-432` `set_adapter_context(...)` | `baseline=self._preset_manager.get_seasonal_setpoints` |
| `hvac.py:4640-4668` `_s10_desired` | low = house heat; high = `resolve_range(...).cool_high` |
| `hvac.py:7580-7589` `_w1c_min_delta_f` | the entity → zone lookup pattern |
| `hvac_override.py:2619-2700` `async_startup_audit` | one house pair before the zone loop (`:2623`), then per-zone `reference_setpoints` (`:2681`) |
| `hvac_override.py:1380` `set_baseline_resolver` | resolver registered by `hvac.py:418` |
| `hvac_predict.py:1033-1071` `_resolve_baseline_range(zone_id)` | ignores `zone_id`; returns (heat, cool) from the house pair |
| `hvac_preset.py:126-175` `get_seasonal_setpoints` | CM options over `SEASONAL_DEFAULTS`; returns (cool, heat), Bug Class #49 |
| `hvac_zones.py:46-60` `_min_delta_from`; `:218`, `:575-610`, `:678` | how a Zone → Thermostat field reaches `ZoneState` (merge = max across siblings) |
| `config_flow.py:219` `_flatten_sections`; `:1320-1330` `MIRROR_KEYS_ZONE_HVAC`; `:3945` `_auto_mirror_to_siblings` | section flattening and sibling mirroring |
| `config_flow.py:12129` `async_step_zone_hvac`; `:12176-12178` its `_flatten_sections(user_input, (ADVANCED_SECTION,))` | the Zone → Thermostat step |
| `config_flow.py:8657-8960` `async_step_hvac_baseline_presets` | house baseline editor; deadband check `:8779-8783` against `BASELINE_MIN_DEADBAND` = 3 (`hvac_const.py:1353`) |
| `preset_overrides.py:41-84`, `:157-202` | `heat_low/heat_high` reserved; `resolve_range` resolves `cool_*` only |
| `sensor.py:11672` | `ura_active_preset_overrides` display uses the house baseline |
| `dynamic_preset.py:870-921` | DPM anchor: house `home` cool for the calendar season → `home_high`; `home_low = home_high − 7`; adds zone offset + adjustment |
| `energy_const.py:1337-1352`, `:1359-1362` | DPM per-zone bucket ranges; guest per-zone cool keys |

### 1c. Prior-art scan: REUSE or BUILD, per piece

Greps (2026-12-21) over `const.py`, `hvac_const.py`, `energy_const.py`, `config_flow.py`, `options_flow.py`, the entity
platforms, `domain_coordinators/*.py`, `docs/planning/*`:
- `zone_baseline|per_zone_baseline|hvac_zone_.*_heat|zone_preset_range|hold_style` → no hits, except a comment at
  `weather_manager.py:665`.
- `get_seasonal_setpoints(|_resolve_baseline_range(|_CTX.baseline|reference_setpoints(` → the §4/§5 lists.
- `zone_guest_home_cool_low|ZONE_GUEST_HOME_COOL_LOW` → defined at `energy_const.py:1359-1362` only. No form, no reader.
- `ZONE_DYNAMIC_PRESET_COOL_HOME_LOW|zone_dynamic_preset_cool_home_low` → `energy_const.py` + `dynamic_preset.py` only.
  No literal in `config_flow.py`.

| Piece | Verdict | Where / why |
|---|---|---|
| Range hold on ecobee | **REUSE** Branch R (option B) | `hvac_strategy.py:1885-1918`, `:1948-1960` |
| Comfort select hold | **KEEP** behind `select` style (KEEP+DOCUMENT) | `_hold_select`, `emit_select_comfort` |
| Branch choice | **EXTEND** `_branch_for`: two rungs | `:1343` |
| Per-thermostat config read | **REUSE** the min-gap pattern (field → mirror → `ZoneState` → entity lookup) | `hvac_zones.py:218/580/607/678`, `hvac.py:7580` |
| House Seasonal Baselines | **REUSE**, unchanged | `hvac_preset.py:126` |
| Zone baseline helper | **BUILD** `HVACCoordinator.zone_baseline(zone_id, preset, season=None)` | nothing equivalent |
| Adapter zone-baseline input | **BUILD** a new optional `AdapterContext.zone_baseline(entity_id, preset)` field. `baseline` is left untouched (no test fake changes; INV-C) | `hvac_strategy.py:1018` |
| Adapter hold-style input | **BUILD** a new optional `AdapterContext.hold_style(entity_id)` field | same |
| `PresetOverride.heat_low/heat_high` + `resolve_range` | **NOT BUILT** (§3.2); fields stay reserved, docstring updated | `preset_overrides.py:50-51` |
| Guest per-zone cool keys `CONF_ZONE_GUEST_{HOME,SLEEP}_COOL_{LOW,HIGH}` | **NOT REUSED** | cool-only and guest-gated, with no form and no reader. A different concept (a guest-mode override, priority 50). Left as they are; this plan does not wire them |
| DPM per-zone bucket ranges `CONF_ZONE_DYNAMIC_PRESET_<bucket>_<preset>_{LOW,HIGH}` | **NOT REUSED** | per weather bucket, cool-only, Energy-coordinator-owned. A different axis from a static per-zone comfort range |
| Per-zone form fields | **BUILD** 8 fields, Zone → Thermostat, own collapsed section | NEW |
| Field validators | **REUSE** the house editor's bounds + the `BASELINE_MIN_DEADBAND` rule | `config_flow.py:8779-8783` |
| Trip-wire | **BUILD** strategy verb `note_hold_mismatch`; **REUSE** the Repair machinery | `hvac_strategy.py:1652-1690` |
| Display of per-zone values | **EXTEND** the `zone_N_status` attributes | `hvac_zones.py` zone status attrs |
| Persistence | **REUSE** `__w1c_adapter`, unchanged; per-zone ranges are config | — |

**Keeping the three per-zone surfaces apart (labels and placement):**
- New: Zone → Thermostat, section **"Zone comfort ranges (every season)"**, fields "Home heat to", "Home cool to", and so on.
- DPM bucket ranges: the Energy coordinator's Dynamic Preset settings. Help text: "weather-bucket cooling, Energy".
- Guest keys: no UI today.
- The new section's description says: "These replace the house Seasonal Baseline for this thermostat. Dynamic Preset
  weather adjustments still apply on top."

### 1d. Memory bodies pulled
- `feedback_thermostat_brand_layer_is_thin_command_adapter`
- `feedback_portability_imperative`
- `reference_hvac_state_of_play`
- `feedback_marginal_benefit_pushback`
- `feedback_extend_existing_never_rebuild`
- `feedback_no_shadow_mode_day1_correct`
- `feedback_coincidental_equality_masks_concept_split`: the root cause is a coincidental equality, device comfort ==
  URA baseline.
- `feedback_wire_in_anchor_mandatory`

---

## 2. What failed (code-verified)

1. `hold_preset` → `_branch_for`: nothing is stored for (entity, preset, season) → Branch S → `select_option home`. The
   unit holds its OWN comfort: Upstairs 70/75, Master Suite 70/75, Downstairs 72/77.
2. S10 with DPM off returns the house baseline. Ecobee `set_preset_range` sees `want == _baseline_wire(...)`
   (`hvac_strategy.py:2049-2050`) and deletes the entry, so the branch stays S. `preset_range_by_zone` stays empty.
3. `preset_of` reads the select label, then the settled legs, and returns `home`. S1 sees "reads target", so
   `hold_needs_reassert` returns False. URA believes it holds Home.
4. `reference_setpoints` returns `settled` (70/75). The arrester would measure a wall change against the device numbers.

---

## 3. Design decisions

### 3.1 ecobee hold: always a range (default)

| Option | Ingredients | Gain over A |
|---|---|---|
| **A. Range by default; select opt-in** | none new (option B path) | — |
| B. Select, read back, upgrade | timed seam (180 s echo, lazy settle), two writes per hold, ≤ 3 min on wrong numbers | display label only |
| C. Learn device legs | B + a persisted learned table that goes stale on app edits | same |

**Verdict A.** B is parked, revival trigger: "operator wants the comfort name on the display AND the unit exposes
`VENDOR_ECOBEE_*` number entities (Branch D)".

**The ladder in `_branch_for(hass, entity, preset)`, top to bottom:**
1. freeze → R
2. **a per-zone pair exists for (entity's zone, preset) → R** (new; orchestrator ruling; the device cannot carry it)
   > **SUPERSEDED 2026-12-23 for style `select`** by WIGTON-ECOBEE-ZONE-PRESET-MATCH-1 (`PLANNING_ecobee_zone_preset_match.md`, STATE_OF_PLAY §10 C43): under `select` the shared comfort check decides (match / unchecked → fall through to rung 3; mismatch / unverifiable → R). Style `range` unchanged.
3. a stored S10 composition → R
4. **hold style `range` → R** (new; default)
5. style `select` → today's ladder from the vacation rung on, unchanged

Rung 2 sits beside rung 3 so a `select`-style unit still holds per-zone numbers. The style × per-zone matrix is tested
(D1).

**Rehydrated select holds (completeness M4; REVISED by Build 1 fix-up B-HIGH-1).** A `held` entry with `mode == select`
is KEPT under `range` style; it is never dropped. Dropping it (the first build) made a device comfort that differs from
the baseline read `manual` through `preset_of`: with the arrester off, gate (d) then refused S1 forever; with it on, the
startup audit booked an override no one made. Kept, `preset_of` reads the held label and R1 (`hold_needs_reassert`,
branch R vs `held.mode == select`) writes a range on the first ungated full tick. The M4 hazard (the arrester measuring
against the stale `settled` device comfort while a §9e gate holds S1 off) is closed by ONE style-aware read,
`EcobeeHomeKitStrategy._reference_held`: a select `held` under style `range` counts as nothing held, so
`reference_setpoints` returns the caller's baseline. That read applies equally to a hold restored from disk, one kept
in memory across a CM reload, and one left by a runtime style change. Test with an immune hold active.

**Nothing held = no claim (fix-up 2, operator ruling 2026-12-21).** Under style `range`, an ecobee with nothing held
(no range or select `held`, or a select `held` that `_reference_held` ignores) reads `""` (no claim) from `preset_of`
(`hvac_strategy.py`, the heat_cool fallback after the unique-range match), never `manual`. That is the normal
first-enable state at a new ecobee house. `preset_of` is the one read both S1 (`update_zone_climate_state` →
`zone.preset_mode`, then `_w1c_is_manual` at the S1 decision) and the arrester (`async_startup_audit` via
`_w1c_preset_of` / `_w1c_is_manual`, and `_handle_climate_change`'s classifier) use, so they agree: S1 writes the
effective range on the first ungated full tick (gate d refuses only a `manual` zone), and the arrester books no
override, compromise or grace. The write stamps `held` (existing path); from then on a person's change reads `manual`
and is booked as today. Style `select` or an unwired context: `manual`, option C unchanged. Carrier/Generic untouched.
Trade-off accepted: a person's change on an ecobee URA has never held is not arrested until URA's first write.
A person's hold always wins (fix-up 3): S1 writes a no-claim zone only on a tick where gates (a/b), (c) and (e) are all
clear (`_w1c_is_no_claim` + `_reassert_refused(zone_id, ("a_b", "c", "e"))`, the R1 re-assert gates), checked before
the S1 decision branches; (d) is irrelevant, the zone is not `manual`.

### 3.2 Per-zone ranges: baseline layer, not the override engine

- `resolve_range` has two callers: `_s10_desired` (`hvac.py:4661`) and `sensor.py:11680`. The arrester, startup audit,
  pre-arrival/banking and ecobee `effective_range` never call it.
- `heat_low/heat_high` have no producer.
- A static operator value is a different BASELINE for the zone, not a prioritised opinion.

So there is one zone-aware baseline. S10 composes DPM's `cool_high` on top of it. DPM itself now anchors on the zone
baseline (§3.3), so DPM output and per-zone values compose; neither silently replaces the other.

### 3.3 DPM anchor: zone baseline (contained change)

`dynamic_preset.py:895-903` reads `_pm.get_seasonal_setpoints("home", season=_season)` and uses only the cool leg
(`home_high`; `home_low = home_high − 7`). Change: when the HVAC coordinator is reachable, read
`hvac.zone_baseline(zone_id, "home", season=_season)` instead. Otherwise keep the existing PM read. `zone_id` is already
in scope.
- The change is one call inside one `try`, read-only, with no new state.
- The season stays the calendar season passed in, so DPM's "do not mutate the PM" rule (`:876-884`) still holds.
- With no per-zone values, `zone_baseline` returns `get_seasonal_setpoints("home", season)`, byte-identical.
- The −7 low side is untouched (retired concept, out of scope).

Lookup of the HVAC coordinator: the coordinator-manager pattern already used by `hvac.py` `_s10_pass` (the reverse
direction). Read-only, guarded `try`; on any failure, the PM read. **Chosen over a carve-out:** the change is contained,
and a carve-out would let Master Suite's per-zone cool be silently replaced by a house-anchored DPM value wherever DPM is
on.

### 3.4 Where the per-zone value lives
- Zone → Thermostat step (`async_step_zone_hvac`), its own collapsed section `zone_comfort_ranges`, mirrored with
  `MIRROR_KEYS_ZONE_HVAC`.
- HVAC zone == thermostat. Not seasonal (O3): a blank preset inherits the seasonal house value.

**Clearing (build-prediction H2).**
- Fields use `suggested_value` (not `default`) so an empty submit stays empty.
- When the `zone_comfort_ranges` section is sent (present in `_present` from `_flatten_sections`), every per-zone key
  absent from the flattened input is DELETED on the edited zone AND on its siblings, inside the same
  `async_update_entry`.
- When the section is not sent, stored values are kept.
- The section key is added to the `_flatten_sections` tuple at `config_flow.py:12176-12178`, so it becomes
  `(ADVANCED_SECTION, ZONE_COMFORT_RANGES_SECTION)`.
- Tests: `test_form_clear_field_removes_from_zone_and_siblings`, `test_section_not_sent_keeps_values`.

**Siblings (build-prediction M1).**
- A sibling ZM zone with NO per-zone keys for preset P does not disagree.
- Disagreement is per preset: two siblings with different pairs for P. That preset falls back to the house value, and
  a Repair `zone_comfort_range_conflict` names the thermostat and preset.
- When a ZM zone is linked to a thermostat that already carries per-zone values (thermostat field set or changed), those
  values are mirrored onto it in the same save (the existing mirror path, run from the sibling that has values).

**Validation (build-prediction M5).**
- Whole degrees: `NumberSelector(step=1)`.
- Both legs or neither, per preset.
- Bounds as the house editor.
- `cool − heat ≥ max(BASELINE_MIN_DEADBAND, min_gap)`, where `min_gap` = the submitted min-gap value if present, else the
  stored one, else 5.
- A stored pair that fails these checks at read time (hand-edited) is ignored for that preset: house value, plus one
  INFO per (thermostat, preset, pair).
- `wire_range` keeps its gap widening for raw writes. The "widened" INFO fires once per (entity, pair) from the helper,
  never inside `wire_range`.

### 3.5 Tuple order (build-prediction M2 / completeness M3)
- `get_seasonal_setpoints` and `zone_baseline` return **(cool, heat)**, Bug Class #49.
- `wire_range(heat, cool)` returns **(heat, cool)** = (`target_temp_low`, `target_temp_high`).
- `_resolve_baseline_range` returns **(heat, cool)**. E9 swaps the pair once, at the helper boundary.
- Every new test that touches a pair uses asymmetric values (71/76 vs 72/77) so a swap shows up.

### 3.6 Boot ordering
- `ZoneState.preset_ranges` is filled in zone discovery, alongside `thermostat_min_delta_f`. That runs before
  `async_startup_audit` (first decision cycle) and before the first S1.
- While the zone map is empty, `zone_baseline` returns the house value.
- The adapter's `zone_baseline(entity, preset)` returns the house value when the entity maps to no zone.

---

## 4. Producer and consumer checks

### 4.1 Value 1: the ecobee branch
**Producer:** `_branch_for`. New inputs: `AdapterContext.zone_baseline` (per-zone pair present?) and
`AdapterContext.hold_style`.

**Fire check (2026-12-21, apply log):** Branch S 3 fires (18:54:51), Branch R 0, S10 `set_preset_range` 0 stored.

**Consumers (trust decisions):**
- `hold_preset` `:1858` (S1)
- `pin_preset` `:1936` (S4, S7, A10, S11, S13 return, egress resume, S9)
- `set_preset_range` `:2058` (S10)
- `hold_needs_reassert` `:1577`

**Forward trace:** branch → funnel → device legs → `held` → `reference_setpoints` → arrester booking.

### 4.2 Value 2: the zone baseline (cool, heat)
**Producer:** `zone_baseline(zone_id, preset, season=None)`. For a preset, if `ZoneState.preset_ranges` has a valid
non-conflicting pair, return it. Otherwise return `get_seasonal_setpoints(preset, season)`. The adapter context's
`zone_baseline(entity_id, preset)` maps entity → zone and returns the same.

**Health:** CM options (read live 12-21) and the ZM → `ZoneState` path (min-gap rides it today). The external
cross-check is the live legs on the unit (§9).

**Fire check:** the new value has no history. Its zero-fire guard is D3, which fires when a unit does not hold the
helper's pair.

| # | Consumer | Class |
|---|---|---|
| C1 | `hvac.py:403` `_arrester_reference` | trust |
| C2 | `hvac_override.py:2623` startup audit (moves into the zone loop) | trust |
| C3 | `hvac.py:4650` `_s10_desired` | trust (write) |
| C4 | `hvac_predict.py:1061` `_resolve_baseline_range` (callers `:626`, `:771`, `:1123`, `:1419`, `:1459`, `:1744`) | trust (write) |
| C5 | `hvac_strategy.py:1255` `_baseline_wire` → `effective_range`, `preset_range_original`, the `:2049` delete, the vacation rung, the `preset_of` fallback | trust |
| C6 | `hvac_strategy.py:1638` `reference_setpoints` unsettled-select branch | trust |
| C7 | `sensor.ura_hvac_coordinator_zone_N_status` new attribute `comfort_ranges` (per preset: `{heat, cool, source: zone\|house}`) and `sensor.py:11672` resolved ranges | display |
| C8 | `dynamic_preset.py:901` DPM anchor | trust (DPM output) |

---

## 5. Emission / decision-site enumeration (re-run at review; the list is a hypothesis)

| Site | Change |
|---|---|
| E1 `hvac_strategy._branch_for` | rungs 2 and 4 (§3.1) |
| E2 `hvac_strategy._baseline_wire(entity, preset)` | `_ctx_zone_baseline(entity, preset)` → falls back to `_CTX.baseline(preset)` when the field is None |
| E3 `hvac_strategy.reference_setpoints` `:1638` | same helper |
| E4 `hvac_strategy.set_preset_range` `:2049` | unchanged code; compares to the zone baseline through E2 |
| E5 `hvac.set_adapter_context(...)` | new kwargs `zone_baseline=self._w1c_zone_baseline` (entity_id required) and `hold_style=self._w1c_hold_style`; `baseline=` unchanged |
| E6 `hvac._arrester_reference` | `self.zone_baseline(zone_id, target, season)` |
| E7 `hvac._s10_desired` | `self.zone_baseline(zone_id, preset)` |
| E8 `hvac_override.async_startup_audit` | per zone, inside the loop: `(cool, heat)` from `self._baseline_resolver(zone_id, target_preset)`. The resolver (E6) already applies `reference_setpoints` once, so `:2681` is REMOVED. Exactly one `reference_setpoints` per zone. Resolver unwired (None) → today's path: one house pair, then `reference_setpoints` per zone |
| E9 `hvac_predict._resolve_baseline_range` | `coord.zone_baseline(zone_id, target_preset)` → returns (heat, cool) (swap here) |
| E10 `sensor.py:11672` + zone status attrs | `zone_baseline`; new `comfort_ranges` attribute |
| E11 `AdapterContext` | new fields `zone_baseline: Optional[Callable[[str, str], Any]]`, `hold_style: Optional[Callable[[str], str]]`; `set_adapter_context` accepts them; teardown resets them |
| E12 Carrier/Generic `reference_setpoints` | unchanged; receive the zone pair from E6 |
| E13 `dynamic_preset.py:895-903` | zone anchor (§3.3) |
| E14 `reference_setpoints` (`_reference_held`) | a select-mode `held` under `range` style is not a reference; it stays held (§3.1, fix-up B-HIGH-1) |
| E15 `hvac.py` S1 per-zone pass | call `note_hold_mismatch` (D3) |

**Lints** (`quality/tests/test_hvac_zone_baseline_lint.py`):
- (a) In `hvac*.py`, `dynamic_preset.py` and `sensor.py`, `get_seasonal_setpoints(` appears only in `hvac_preset.py`,
  `HVACCoordinator.zone_baseline`, the E8 unwired fallback, and the DPM PM fallback (each allow-listed with a reason).
- (b) `_CTX.baseline(` appears only inside the E2/E3 fallback helper.
- (c) `_ctx_zone_baseline(` is always called with an entity id.

---

## 6. Falsifiable invariants (reviewer D breaks these)

**Notation.** `zb(Z, P)` = `zone_baseline(Z, P)` = (cool, heat). `eff(E, P)` = `wire_range(heat, cool)` of the stored S10
composition for (E, P, season) if any, else of `zb(zone(E), P)` → (low, high).

**INV-EH.** Take an ecobee entity E of HVAC zone Z with an S1 target preset P. Preconditions:
- the HVAC coordinator is enabled, Zone Intelligence is on, and observation mode is off;
- E is readable (not `unavailable`/`unknown`) and its mode is `heat_cool` (B1 reaches it);
- freeze is off and Z is not egress-paused;
- no §9e gate is active on Z: (a/b) person-protected hold, (c) arrester grace/compromise, (d) arrester disabled,
  (e) live borrow;
- S1 reaches Z's preset decision on that tick: not skipped by the D7 night-trust `continue`, a row-1 transient hold or a
  pending-arm hold (those `continue`s precede the decision, and the trip-wire, D-LOW-2).

Then within **2 full S1 ticks** E's (`target_temp_low`, `target_temp_high`) equals `eff(E, P)` within 0.5 °F, whatever
the device comfort settings are. This holds under hold style `range` (any P), and under style `select` whenever Z has a
per-zone pair for P.

It is broken by any reachable path that leaves the device comfort in place. That includes a rehydrated select `held`, a
pin from S4/S7/A10/S11/S13/egress/S9, the vacation rung, a style × per-zone combination, and a sibling conflict.

**INV-ZB.** For every reader C1-C8, the pair used for (Z, P) is `zb(Z, P)`. With no per-zone values anywhere, every reader
returns today's values. Carve-outs:
- (i) A Carrier zone with per-zone values outside the S10 rollout: the device holds its own profile while C1/C2 measure
  against the per-zone pair (O4; surfaced by a Repair).
- (ii) A conflicting preset uses the house pair, by rule.

**INV-AR.** On a range-held ecobee, `reference_setpoints(E, P)` = held legs = `eff(E, P)`. With nothing held (incl. a select `held`
under style `range`, which E14 treats as nothing held), it equals `zb(Z, P)`. A wall change of d °F on one leg books `delta_f = d` against that.

**INV-C.** Carrier/Generic with no per-zone fields: every write, reference and ledger row is unchanged.
- The 168 W1-C P1 goldens (`quality/tests/golden/w1c_p1_goldens.json`), Batch C, option C, pre-arrival and DPM suites
  pass with NO test or fake edited, except that the option-C suite (`test_hvac_w1c_p2_ecobee_rev4.py`) gains an autouse
  `select` hold-style pin (its test bodies unchanged), and two hand-made stubs/oracles gain the new field
  (`test_v4513_1_zone_dedup.py` hvac_const stub, `test_forms_release1.py` moved-field list) (A-L1).
- `AdapterContext.baseline` keeps its signature, and the new fields default to None.
- Carrier/Generic never read `hold_style`, and `note_hold_mismatch` is a no-op for them.

**INV-GAP.** No wire range has `high − low` below the thermostat's min gap. Clamp before stamp: `held` stores the
post-`wire_range` values. The form rejects pairs below `max(BASELINE_MIN_DEADBAND, min_gap)`.

**Known tie.** If Away and Vacation hold the same pair (Wigton Master Suite: 67/77 both), the never-held `preset_of`
fallback matches two presets and returns `manual` until S1 holds one and `held` decides. This is expected for at most one
tick after a restart with no `held`. Not a defect; documented in the test.

---

## 7. Deliverables

### D0: evidence probe (read-only; run before re-enable; gates nothing)
`scripts/probes/ecobee_wigton_hold_probe.py`, 14 days, the three Wigton climate entities. Every change of mode and legs,
by local clock minute. Same-minute changes on 2+ days count as schedule steps. Changes within 10 s of a known HA write are
excluded. The report is appended to this plan as evidence for O2.

### D1: hold style + rungs + rehydration (Build 1)
- `hvac_const.py`: `CONF_HVAC_THERMOSTAT_HOLD_STYLE = "hvac_thermostat_hold_style"`, `HOLD_STYLE_RANGE = "range"`
  (default), `HOLD_STYLE_SELECT = "select"`.
- Zone → Thermostat, `advanced` section, selector "ecobee hold": "Hold URA's numbers" / "Use the thermostat's comfort
  settings". In `MIRROR_KEYS_ZONE_HVAC`.
- `ZoneState.thermostat_hold_style` (sibling disagreement → `range` + one INFO).
- E1 (rung 4 in Build 1; rung 2 lands in Build 2 with the fields), E5 (`hold_style`), E11, E14.

**Acceptance**
- **Verify:** `range`, device comfort 70/75, baseline 72/77 → `hold_preset(home)` sends one `set_temperature` 72/77 and
  zero `select.select_option`; `held = (home, range, 72, 77)`. Under the bug: one select row, no `set_temperature`.
- **Verify:** `select` style, no per-zone values → byte-identical to option C (its suite unchanged except an autouse
  `select` pin, A-L1).
- **Verify:** a rehydrated select `held` under `range` is kept (the zone reads its label) but is not a reference. With
  arrester off it is re-held as a range within 2 full ticks; with arrester on, no override or compromise is booked.
  With an immune hold active (gate a/b),
  `reference_setpoints` returns the zone baseline, not the stale `settled`. After the gate clears, a range lands within
  2 ticks.
- **Verify:** every `pin_preset` site writes a range under `range` (parametrized).
- **Test:** `quality/tests/test_ecobee_hold_style.py::{test_range_default_writes_numbers_not_select,
  test_select_style_byte_identical, test_rehydrated_select_held_kept_under_range_but_not_a_reference,
  test_reference_ignores_stale_select_under_immune_hold, test_pin_sites_range_under_range_style,
  test_vacation_rung_range_style, test_carrier_ignores_hold_style, test_build1_range_held_reasserts_to_zone_pair}`.
  - The last test (written in Build 1 against the house baseline, re-pointed in Build 2) proves `hold_needs_reassert`
    R3 re-holds when the effective pair changes.
  - Mutation anchor: delete rung 4 → `test_range_default_writes_numbers_not_select` RED.
- **Live:** §9 L1-L3, L6.

### D2: zone baseline, fields, every reader (Build 2; ships whole: fields + helper + E2-E10 + E13 together)
- 8 fields `hvac_zone_range_<home|sleep|away|vacation>_<heat|cool>`, section `zone_comfort_ranges` (§3.4).
- `ZoneState.preset_ranges: dict[str, tuple[float, float]]` (preset → (cool, heat)), filled with the min gap (§3.6).
- `HVACCoordinator.zone_baseline`, `_w1c_zone_baseline(entity_id, preset)` (entity required).
- E1 rung 2, E2-E10, E13; lints (a)-(c).
- Repair `zone_comfort_range_conflict`.
- Repair `zone_comfort_range_carrier_outside_rollout` (O4): raised while a Carrier zone has per-zone values and Custom
  Preset Ranges is not applying them: the zone is not in `hvac_s10_rollout_zone_ids`, OR switch 01 is not resolved True
  (fix-up A-M3 / D-MED-1, 2026-12-22); cleared when that stops being true.
- `preset_overrides.py:50-51` docstring points here.

`strings.json` + `translations/en.json` keys:
- `options.step.zone_hvac.sections.zone_comfort_ranges.{name,description}`
- `...sections.zone_comfort_ranges.data.hvac_zone_range_*` (8) and `...data_description.hvac_zone_range_*` (8)
- `options.step.zone_hvac.sections.advanced.data.hvac_thermostat_hold_style` + `data_description`
- `selector.hvac_thermostat_hold_style.options.{range,select}`
- `options.error.zone_range_pair_incomplete`, `options.error.zone_range_gap_too_small`
- `issues.zone_comfort_range_conflict.{title,description}`
- `issues.zone_comfort_range_carrier_outside_rollout.{title,description}`
- `issues.thermostat_not_holding.{title,description}`

**Acceptance**
- **Verify:** Master Suite per-zone Home 71/76 on a `range` ecobee → held 71/76. Upstairs (none) → 72/77.
- **Verify:** a wall change on Master Suite to 73/78 → `override_detected delta_f` 2.0 against 71/76. Against the house
  pair it would read 1.0; against the device comfort 70/75, 3.0.
- **Verify:** `select` style + per-zone Home → rung 2 → range 71/76. `select` style, per-zone Sleep only, preset Home →
  select (the matrix: style {range, select} × per-zone {none, this preset, other preset}).
- **Verify:** startup audit, two zones with different pairs → each delta against its own pair; `reference_setpoints`
  called exactly once per zone; resolver unwired → today's path.
- **Verify:** pre-arrival pre-heat on Master Suite uses 71 + 2. Banking release writes (heat, cool) = (71, 76), not
  (76, 71).
- **Verify:** DPM on, Master Suite per-zone Home 71/76 → DPM `home_high` anchors on 76; with no per-zone values →
  byte-identical DPM output.
- **Verify:** Carrier zone in the rollout with per-zone values → `set_activity_setpoint` (71, 76); outside the rollout,
  or in it with switch 01 off/unresolved → Repair raised, no S10 write.
- **Verify (INV-C):** the listed suites pass with no test or fake edited.
- **Test:** `quality/tests/test_hvac_zone_baseline.py::`
  - `test_unset_is_house_baseline_all_readers`
  - `test_zone_values_reach_every_reader` (parametrized C1-C8)
  - `test_asymmetric_pair_order` (71/76 vs 72/77 at C3, C4, C5)
  - `test_startup_audit_per_zone_single_reference`
  - `test_startup_audit_resolver_unwired`
  - `test_sibling_without_keys_not_conflict`
  - `test_sibling_conflict_per_preset_repair`
  - `test_link_zone_mirrors_existing_values`
  - `test_form_clear_field_removes_from_zone_and_siblings`
  - `test_section_not_sent_keeps_values`
  - `test_form_rejects_gap_below_max_deadband_min_gap`
  - `test_form_pairs_both_or_neither`
  - `test_invalid_stored_pair_falls_back`
  - `test_style_x_per_zone_matrix`
  - `test_dpm_anchors_on_zone_baseline`
  - `test_away_vacation_tie_reads_manual_until_held`
  - `test_zone_status_comfort_ranges_attr`

  Lint: `quality/tests/test_hvac_zone_baseline_lint.py`. Mutation anchors (framing C): revert E2, E6, E7, E8, E9, E13
  or rung 2, one at a time; each turns a named parametrized case RED.
- **Live:** §9 L1, L3-L5.

### D3: invariant trip-wire (Build 1)
- Strategy verb `note_hold_mismatch(hass, entity_id, preset, *, matched, gated, full_tick) -> bool` (True = new raise).
  - Carrier/Generic: return False, count nothing.
  - Ecobee: on `full_tick` with `gated` False and `matched` False, increment a per-entity counter. At
    `ECOBEE_HOLD_MISMATCH_TICKS` raise Repair `thermostat_not_holding` (issue id per entity) and return True once. A
    `matched` tick clears the counter and the Repair. `gated` ticks neither count nor clear.
- **Call site:** `hvac.py` S1 per-zone pass, after the target preset P is resolved, on every full tick:
  - `matched = preset_of_for(...) == P`
  - `gated` = §9e gates (a/b), (c), (e) (the `_reassert_refused` read) OR freeze OR egress-paused OR observation mode
    OR the entity is unreadable OR its mode is not `heat_cool` (INV-EH precondition; B1 owns that drift and its own
    Repair) (A-L2). NOT gate (d): with the arrester off, a mismatch that outlasts N ticks is what the Repair is for
    (fix-up B-HIGH-2).
  - "Consecutive" means consecutive among ungated full ticks: a gated tick neither counts nor clears (A-L3).
  - A no-claim read (`""`, nothing held under `range`) counts as a mismatch; the first full tick writes the range, so it
    clears on the next tick.
  - On True, the coordinator sends one HIGH NM per entity per local day.
- Counts any `preset_of != P`, whichever legs moved (orchestrator ruling).
- **Known blind spot (D-MEDIUM-2, accepted):** a device schedule step under a range hold reads to the arrester as a
  person's change, so it is booked as an override (or absorbed) and D3 never sees a mismatch. No detector in this build;
  the signal is the arrester ledger, checked one-shot after the Wigton enable (operator: "watch the arrester").
- **Test:** `test_ecobee_hold_style.py::{test_mismatch_tripwire_raises_after_n_full_ticks, test_tripwire_quiet_under_gate,
  test_tripwire_clears, test_carrier_never_counts, test_s1_calls_note_hold_mismatch}`. Wire-in anchor: neutering the S1
  call (replace it with `pass`) turns `test_s1_calls_note_hold_mismatch` and
  `test_mismatch_tripwire_raises_after_n_full_ticks` RED.
- **Live:** L6.

### D4: docs (same commits)
- STATE_OF_PLAY: a header entry per build; §4.1 adapter row; §5b "range default, select opt-in". §10 C40/C41 are already
  added.
- `docs/planning/PLANNING_wigton_hvac_enable.md` §3: a banner pointing at C40.
- Card updates.

---

## 8. Knobs

| Knob | Rung | Default | Why | Kill / back-out |
|---|---|---|---|---|
| `hvac_thermostat_hold_style` | 2 (Zone → Thermostat, advanced, mirrored) | `range` | installation property | `select` = option C exactly (when no per-zone values) |
| `hvac_zone_range_<preset>_<heat\|cool>` × 8 | 2 (own section, mirrored) | blank | per-deployment comfort | blank = house value (byte-identical) |
| `ECOBEE_HOLD_MISMATCH_TICKS` | 1 (`hvac_const.py`) | 3 | detection threshold; review-gated | 0 = trip-wire off |

INV-EH's 2 ticks is a property, not a knob. Tolerance, min gap and echo TTL are reused.

---

## 9. Live acceptance (Wigton)

**Order:**
1. Run D0.
2. Set the Master Suite per-zone values: Home 71/76, Sleep 69/74, Away 67/77, Vacation 67/77.
3. Leave hold style at its default.
4. Observation OFF, switch 00 ON, arrester per O2.

No restart while the house sleeps.

| # | One-shot read | Pass | Discriminates against |
|---|---|---|---|
| L1 | 3 climate states ≤ 10 min after enable, house Home | Downstairs 72/77, Upstairs 72/77, Master Suite 71/76 (72/77 after Build 1 alone), all `heat_cool` | bug: Upstairs/Master Suite 70/75 |
| L2 | `climate_write` rows since enable | B1 `set_hvac_mode`, then S1 `set_temperature`; zero `select.select_option` | Branch S live |
| L3 | house Sleep + 15 min | Downstairs/Upstairs 71/76; Master Suite 69/74 | Sleep on device comfort |
| L4 | Master Suite `sensor.ura_hvac_coordinator_*_zone_1_status` attr `comfort_ranges` (resolve the entity through the registry by unique_id) | `home: {heat 71, cool 76, source zone}`; Upstairs zone shows `source house` | display on house values for a per-zone zone |
| L5 | first dial change on Master Suite (supervised or organic) | `override_detected` `delta_f` against 71/76 or 69/74. Omonele is immune, so her change stands but books the delta; anyone else gets compromise or revert to the per-zone pair | reference = device comfort or house pair |
| L6 | 24 h after enable | no `thermostat_not_holding`, `thermostat_heat_cool_not_reached`, or `zone_comfort_range_conflict` Repair | schedule fight / conflict |

Madrone: one-shot read after deploy. Zone 1-3 `climate_write` rows in the first hour have the same shape as the same
hour the day before. No Repair from this plan.

---

## 10. Non-goals
- N1 Branch D (ecobee comfort-number writes): parked.
- N2 Options 3.1 B/C: parked (§3.1).
- N3 DPM's −7 low side and any DPM heat opinion.
- N4 Wiring `PresetOverride.heat_low/heat_high`.
- N5 Seasonal per-zone values.
- N6 B1, the §9e gates, borrow code, the five funnels.
- N7 The pre-existing Carrier + CPR arrester-reference gap with per-zone values unset (carded in W1-C P2).
- N8 The Wigton dashboard generator.
- N9 The guest per-zone cool keys (left as they are).

---

## 11. Tier

**Tier 3.** Triggers:
- One value (the baseline) feeds 8 readers, where one missed site is the failure (Bug Class #53).
- `_branch_for` changes every ecobee preset write and flips a 2026-10-05 operator ruling.
- HVAC control at a second house.

Process:
- Plan: two plan reviews (done, FIX-PLAN, folded here) plus framing G before build.
- Build: `ura-super-builder`, Build 1 then Build 2.
- Code reviews per build: A, B, C (per-E-site mutation), D (breaks INV-EH/ZB/AR at style × per-zone × freeze ×
  vacation≠away × rehydrated held × CPR on/off × DPM on/off × Carrier/ecobee × sibling conflict).
- The orchestrator re-greps E1-E15 and re-runs one mutation.
- Operator checkpoint before each deploy.

---

## 12. Open decisions (default in bold)

- **O1** Flip the ecobee default to range, select opt-in. **Yes.**
- **O2** **Arrester ON at Wigton at re-enable (operator ruling).** The operator answered this before the plan was written:
  "Trust it, watch the arrester", and "Ura manages thermostats and actually has an arrester to manage changes. We should
  use that." D0 runs before re-enable as evidence only; if D0 or the arrester's own ledger shows ecobee schedule steps
  booked as manual overrides, that is the signal to ask Omonele. D0 does not gate the arrester. (Restored 12-21: the
  rev after the plan reviews dropped the ruling recorded in f9b9eadcc and reverted to "wait"; Build 1 review B caught
  the mismatch.)
- **O3** Per-zone values seasonal? **No.**
- **O4** Carrier zone with per-zone values outside the rollout: **allow; raise Repair
  `zone_comfort_range_carrier_outside_rollout`.**
- **O5** S10 rollout at Wigton after Build 1: **leave it empty.**
- **O6** Build order: **Build 1 + D3, then Build 2.**

---

## 13. Plan Completion Tracking (filled at cycle close)

| Item | Status | If not done: why, where tracked |
|---|---|---|
| D0 probe | | |
| D1 hold style + rungs + rehydration | | |
| D2 zone baseline, fields, readers, DPM anchor, Repairs | | |
| D3 trip-wire verb + S1 call | | |
| D4 docs | C40/C41 added with the first draft | |
| Live L1-L6 + Madrone read | | |

---

## 14. Plan-review findings folded into this revision (2026-12-21)

| Finding | Where it landed |
|---|---|
| Completeness HIGH-1 / build-prediction M6: select style × per-zone | §3.1 rung 2; INV-EH; D2 matrix test |
| Completeness M2: DPM precedence | §3.3 (zone anchor), C8, E13, INV-ZB, test |
| Build-prediction M4: D3 shape vs D0 gate | D0 gates nothing; D3 counts any mismatch |
| Build-prediction H1: `_CTX.baseline` signature | E2/E5/E11: new optional field; INV-C "no fake edited" |
| Build-prediction H2: fields not clearable | §3.4 clearing; flatten tuple; two tests |
| Build-prediction M1: siblings | §3.4 siblings; Repair; mirror on link; tests |
| Build-prediction M2 / completeness M3: tuple order, preconditions | §3.5; E9 swap; asymmetric test; INV-EH preconditions |
| Build-prediction M3: D3 wiring | D3 verb + named S1 call site + wire-in anchor + `test_carrier_never_counts` |
| Build-prediction M5: validation | §3.4 validation |
| Completeness M4: stale select `held` | §3.1 rehydration drop (E14); immune-hold test |
| Completeness M5: entity required, `_CTX.baseline` lint | E5; lints (b)(c) |
| Completeness M6: discriminating display | C7 `comfort_ranges` attr; L4 |
| Completeness M7: guest + DPM per-zone surfaces | §1c verdicts and labels; N9 |
| LOW: D2 example | 73/78 |
| LOW: E8 single reference + unwired fallback | E8 |
| LOW: E11 field | E11 |
| LOW: INV-ZB carve-out for O4 | INV-ZB (i) |
| LOW: O4 surface | Repair, not a form warning |
| LOW: boot ordering | §3.6 |
| LOW: build split | D2 ships whole; `test_build1_range_held_reasserts_to_zone_pair` |
| LOW: Away/Vacation tie | INV "Known tie" + test |
| LOW: strings keys | D2 list |
| LOW: root-cause cite | `:2049-2050` |
| LOW: path prefixes | header "Paths" |
