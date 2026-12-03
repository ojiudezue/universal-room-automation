# REV 4 — Dashboard (ura-v8) for the EC energy strategy revision

Sibling of `PLANNING_ec_energy_strategy_revision.md`. It is a separate file because the Build 2 builder is
editing that plan in worktree `agent-aa7db6c8005b47657` (branch `feature/ec-strategy-b2`, which already adds a
"REV 4 — Build 2 as built" section). Merge this file in as "REV 4 — Dashboard (ura-v8)" once Build 2 lands, or
leave it as a sibling.

Operator 2026-12-02: "We have to plan for updates to the URA-8 dashboard from this cycle. All matching the style
and improving it where possible."

Scope: the HA storage dashboard `.storage/lovelace.ura_v8`, Energy view (`views[3]`, path `energy`). Indices below
are from the live file read 2026-12-02 (`/Users/okosisi/ha-config/.storage/lovelace.ura_v8`, 819,949 bytes). Indices
can drift if anyone edits the dashboard before this runs, so re-locate each card by its `name`/`entity` and do not
trust the index alone.

## 0. Institutional context verified

| Item | Verdict | Evidence |
|---|---|---|
| Removed/merged entity references in ura-v8 | **Grepped the whole file** (all 9 views, every string value) for `keep_charge_for_planned_refill`, `size_overnight_grid_fill`, `overnight_fill_margin`, `peak_buffer_target`, `off_peak_drain_very_poor`, `battery_strategy`, `export`, `rte`, `efficien` | See §1. `rte`/`export` hits in rooms/security/health are substrings (`exported`, `alerts`), not energy |
| Other dashboards | `ssh ha grep -l` over `/config/.storage/lovelace*` for the four removed/renamed ids | Only `lovelace.ura_v8` matches |
| Merged switch entity_id | **REUSED.** Unique id `universal_room_automation_energy_buffer_need` is kept (`switch.py` in the b2 worktree, ~1715-1724, `R2_MERGED_SWITCH_UNIQUE_ID`). Live registry: `switch.ura_energy_coordinator_size_overnight_grid_fill`. The entity_id does **not** change; only the name becomes "Smart Battery Fill" | registry read over ssh 2026-12-02 |
| Retired R1 switch | `switch.ura_energy_coordinator_keep_charge_for_planned_refill` (unique `..._energy_prepeak_preserve`) is removed from the registry by `migrate_r1_r2_switch_merge` (b2 `switch.py` ~1727). **Not on ura-v8** | grep: 0 hits |
| Retired very_poor drain | `number.ura_energy_coordinator_off_peak_drain_very_poor` is removed by `migrate_retire_very_poor_drain` (b2 `number.py` ~2111). **On ura-v8: 1 hit** | §1 |
| Fill Safety Margin | **REUSED** unique `..._energy_buffer_need_margin` → `number.ura_energy_coordinator_overnight_fill_margin` (name only changes, b2 `number.py` ~2162). Not on ura-v8 | registry + grep |
| Max Pre-Peak Fill | **REUSED** `number.ura_energy_coordinator_peak_buffer_target` (name only, b2 `number.py` ~1511). On ura-v8 with a hard-coded name "Peak Buffer Target" | §1 |
| Summer Peak Export switch | **NEW** in Build 2 (b2 `switch.py` ~1770, factory key `peak_export`). entity_id not yet in the registry | resolve after restart, §5 |
| Battery Efficiency number | **NEW** (b2 `number.py` ~2098, `BatteryRoundTripEfficiencyNumber`). entity_id not yet in the registry | resolve after restart |
| Battery Efficiency Measured sensor | **NEW** (b2 `sensor.py` ~10065, unique `..._energy_battery_efficiency_measured`). State = measured RTE; attrs `setting`, `drift`, `measured_days`, `measured_at`, `status` (`ok`/`watch`/`drifted`/None, `energy_rte_measure.py:109`; watch > 0.02, drifted > 0.03, `energy_const.py:332-333`) | |
| Strategy sensor attrs | Verified in b2 `energy_battery.py` ~9325-9360: `peak_buffer_target` (= `_display_buffer_target()`, effective), `peak_buffer_target_operator`, `window_forecast_source`, `buffer_need_pct`, `window_net_load_forecast_kwh/_days`, `buffer_need_enabled`, `buffer_need_margin`, `buffer_need_sized_evaluations_tonight`, `buffer_need_last_night` (dict: `window_start`, `sized_evaluations`, `unavailable_evaluations`, `last_source`, `alerted`; ~5708), `buffer_need_last_shortfall` (dict: `window_start`, `window_end`, `sized_need_pct`, `shortfall_kwh`, `floor_ticks`; ~5771), `battery_rte_setting`, `battery_rte_measured(_at,_days)`, `peak_export_planned`, `peak_export_reason`, `dtg_desired`, `dtg_stop_level`, `dtg_reason`, `prepeak_preserve_enabled`, `prepeak_preserve_floor` | **Build 2 is still in progress; these names may still shift.** Re-grep the merged branch before editing |
| Style patterns | `button_card_templates.stat` (grid `'i n' 'v v' 's s'`, 128 px, radius 30, `var(--contrast2)`, colour from `variables.color` → `var(--<c>-dark)`); palette in use: blue 44, teal 29, green 17, purple 13, orange 6, yellow 5, red 4, pink 3. Controls are core `tile` + `features: toggle` (cols 6) or `numeric-input` slider (cols 12, rows 2). Dynamic colour pattern copied from "Drain target tonight" (energy sec 5 card 4) | dashboard JSON |
| Render/CPU constraints | `AUDIT_ura_v8_panel_render_spin_2026_10_26.md`: `triggers_update` only 5 uses, `states[...]` reads without it go stale; avoid `now()` in high-rate templates; no new apexcharts | read |
| Docs read | `URA_V8_DESIGN_PASS_2026_10_19.md`, `AUDIT_ura_v8_dashboard_2026_09_28.md`, `AUDIT_urav8_cost_forecast_cards_2026_11_02.md`, `AUDIT_ura_v8_panel_render_spin_2026_10_26.md`, `docs/dashboards/ura_v8_energy_ev_detail_card.md`, `ura_v6_v8_solar_aware_ev_and_census_cards.md`; plan REV 3/REV 2 and the b2 REV 4 diff; README_v5.108.45 | |

Config-first: no setting removes the need. Removed entities leave "Entity not available" rows, and new knobs are
only reachable through the device page without dashboard edits.

## 1. Breakage inventory (must be fixed in the same deploy window)

**Hard breaks: 1.**

| # | View / section / card / row | Reference | Why it breaks | Fix |
|---|---|---|---|---|
| B-1 | energy · `sections[3]` ("Right Now") · `cards[8]` entities "Battery Plan" · `entities[6]` | `number.ura_energy_coordinator_off_peak_drain_very_poor` ("Night drain · very poor") | Entity removed from the registry by the Build 2 migration → yellow "Entity not available" row | Delete the row. The four remaining drain rows stay as they are |

**Soft (label now wrong, card still renders): 2.**

| # | Location | Today | Fix |
|---|---|---|---|
| S-1 | energy · `sections[12]` "Energy Controls" · `cards[8]` tile | `name: "Peak Buffer Target"` hard-coded on `number.ura_energy_coordinator_peak_buffer_target` | `name: "Max pre-peak fill"` |
| S-2 | energy · `sections[5]` "Battery Strategy Detail" · `cards[5]` stat "Grid charge to" | subtitle `'peak buffer '+peak_buffer_target+'%'`. After Build 1 `peak_buffer_target` is the **effective** (need-sized) target, so the subtitle repeats the headline value and never shows the cap | Replaced by C-1 below |

**Checked, no break:** merged switch keeps `switch.ura_energy_coordinator_size_overnight_grid_fill`; retired
`keep_charge_for_planned_refill` switch and `overnight_fill_margin` number are not referenced anywhere in ura-v8 or any
other `lovelace*` file. The 20 other `battery_strategy` reads (Now view, Energy sec 0/2/4/5/6/7/9) use attrs Build 2
does not rename (`arbitrage_target` is still emitted, ~9326).

## 2. New and changed cards (Energy view, sec 5 "Battery Strategy Detail")

Improve the existing section, add no new section. Sec 5 today has 8 `stat` cards in pairs (cols 6) plus a footer
markdown. After this change it has 10 stats (5 rows) plus the same footer.

### C-1 "Grid charge to" → "Fill tonight" (change in place, sec 5 card 5)
Same `stat` template, same entity, same icon.
- `v`: `peak_buffer_target` + `%` (effective target), `—` if null.
- `s`: `'max '+peak_buffer_target_operator+'%'` + (if `window_net_load_forecast_kwh != null`) `' · '+kwh.toFixed(1)+' kWh need'` + `' · '+source label`.
  Source labels: `need`→`sized`, `cap_window`→`full cap`, `forecast_missing`→`no forecast`, anything else →
  the raw value with `_` replaced by spaces (unknown values stay visible rather than mapping silently).
- `variables.color`: `need` → `green`, `cap_window` → `blue`, `forecast_missing` → `orange`, null/other → `neutral`.
- Reads only its own entity → no `triggers_update`.

### C-2 NEW "Last window" stat (insert after C-1)
Morning/evening window outcome from the R2 trip-wires. Entity = the strategy sensor (own-entity reads only).
- `v`: if `buffer_need_last_shortfall` exists and its `window_start` ≥ `buffer_need_last_night.window_start` →
  `'short '+shortfall_kwh+' kWh'`; else if `buffer_need_last_night` exists → `'covered'`; else `'—'`.
- `s`: `'sized '+buffer_need_sized_evaluations_tonight+'× tonight'` + (last night `alerted` → `' · alert sent'`).
- colour: short → `red`; covered → `green`; none → `neutral`.
- Icon `mdi:battery-clock`. `tap_action: more-info` (inherited) opens the strategy sensor's attributes for detail.
- The "≥ window_start" comparison is an ISO-string compare of two isoformat values from the same tz; the builder
  verifies both are emitted in the same tz before relying on it, otherwise compare with `Date.parse`.

### C-3 NEW "Battery efficiency" stat (insert after C-2)
The operator wants the status colour visible next to the setting.
- `entity`: the Battery Efficiency Measured sensor (resolved entity_id, §5).
- `triggers_update`: [the Battery Efficiency number]. The sensor re-renders on itself; the number is read via
  `states[...]` and would go stale without it (render-spin audit, line 34). Both change monthly or on operator turn, so
  the cost is negligible.
- `v`: `measured.toFixed(2)+' / '+setting.toFixed(2)` (measured / set). If measured is null → `'set '+setting`.
- `s`: status word + `' · '+measured_days+' d'` + (if `measured_at`) `' · '+measured_at.slice(0,10)`.
  `measured_at` sliced as a string, no `now()`.
- colour: `ok` → `green`, `watch` → `yellow`, `drifted` → `red`, null → `neutral`. Icon: `entity.attributes.icon`
  is not set; use `icon: "[[[ return entity.attributes ... ]]]"` only if the stat template accepts JS icons, otherwise
  leave it fixed at `mdi:battery-sync`. The colour carries the status either way.
- `tap_action: {action: more-info, entity: <Battery Efficiency number>}` so a tap goes straight to the setting.

### C-4 Summer export: footer line, no new card (sec 5 card 9 markdown)
A dedicated export card would read "off" for 8 months a year. Instead, append to the existing footer markdown,
behind a condition:
`{% if a.peak_export_planned or a.dtg_desired %}<br>📤 **Peak export** {{ 'on' if a.dtg_desired else 'planned' }}`
`{% if a.dtg_stop_level is not none %} · stops at {{ a.dtg_stop_level }}%{% endif %} · <small>{{ a.peak_export_reason or a.dtg_reason or '' }}</small>{% endif %}`
Silent in winter and shoulder. The kill switch is in Settings (§3).

Not added (parsimony): no forecast chart, no separate "prepeak preserve floor" card (R1 is now folded into Smart
Battery Fill; `prepeak_preserve_floor` stays in more-info). Parked: a 30-day shortfall history strip. Revisit if
shortfalls exceed ~2/month (the same trigger as the parked margin auto-tune, plan REV 4 D-8).

## 3. Settings ("Energy Controls", sec 12) and "Battery Plan" (sec 3 card 8)

Labels are ≤3 words in plain language and match the entity names, so the device page and the dashboard agree.

| Card | Change | Card shape (copied from) |
|---|---|---|
| NEW tile `switch.ura_energy_coordinator_size_overnight_grid_fill`, name "Smart Battery Fill" | Insert first after the heading, cols 12. It is the arc's main kill switch | toggle tile (sec 12 card 1) |
| NEW tile Summer Peak Export switch, name "Summer export" | after "Grid cap", cols 6 | toggle tile |
| existing 7 toggles | unchanged; with Summer export that makes 8 → 4 even rows | — |
| tile `number.…peak_buffer_target` | rename "Max pre-peak fill" (S-1), keep slider, cols 12 rows 2 | existing |
| NEW tile `number.ura_energy_coordinator_overnight_fill_margin`, name "Fill safety margin" | after Max pre-peak fill, cols 6, rows 2, slider | numeric-input tile (sec 12 card 8) |
| NEW tile Battery Efficiency number, name "Battery efficiency" | cols 6, rows 2, `numeric-input` style `buttons` (0.01 steps on a slider are fiddly on a phone) | numeric-input tile |
| Battery Plan entities (sec 3 card 8) | delete row 6 (B-1); rows 0-5 unchanged | — |

## 4. Order, backup, rollback

1. Build 2 merges and deploys; HA restarts (not while the house sleeps).
2. **Right after the restart**, before any card edit: verify that the two migrations ran. Registry shows no
   `keep_charge_for_planned_refill` or `off_peak_drain_very_poor`; then resolve the new entity_ids (§5).
3. Backup: `mkdir -p docs/dashboard-prototypes/ura-v8-backups && ssh ha "cat /config/.storage/lovelace.ura_v8" >
   docs/dashboard-prototypes/ura-v8-backups/$(date +%Y%m%dT%H%M%S)_pre_ec_strategy_b2.json` and check it parses
   (`python3 -m json.tool >/dev/null`) and its size is about 820 KB.
4. Edit through the HA frontend raw config editor or `lovelace/config/save` over the websocket, **not** by writing
   the `.storage` file while HA runs (HA owns that file and overwrites it). Apply B-1, S-1, C-1..C-4 and §3 in one save.
5. Rollback: save the backup JSON's `data.config` back through the same API.
6. Commit the backup plus a short `docs/dashboards/ura_v8_ec_strategy_b2_cards.md` (card JSON as built) per the
   dashboard-docs convention.

Tier: Tier 1 (dashboard-only, no code, no persistent state beyond the lovelace config, which has a backup). One
adversarial review of the card JSON diff before save: style match, entity ids registry-resolved, no stale `states[]` reads.

## 5. Entity-id resolution (registry, never name guessing)

After restart, resolve by unique_id from `core.entity_registry` (or `ha_search_entities` + registry check):
- Summer Peak Export: platform `switch`, unique_id built by the switch factory from key `peak_export`. Confirm the
  exact unique_id in the merged `switch.py` `_ec_switch_factory` before the lookup.
- Battery Efficiency: platform `number`, the `BatteryRoundTripEfficiencyNumber` unique_id from the merged `number.py`.
- Battery Efficiency Measured: `universal_room_automation_energy_battery_efficiency_measured`.

The likely ids (`switch.ura_energy_coordinator_summer_peak_export`, `number.ura_energy_coordinator_battery_efficiency`,
`sensor.ura_energy_coordinator_battery_efficiency_measured`) are **predictions only**. Use the registry value.

## 6. Acceptance criteria

- **Verify:** after the save, a re-grep of the live `lovelace.ura_v8` for `off_peak_drain_very_poor`,
  `keep_charge_for_planned_refill` and `"Peak Buffer Target"` returns 0, and every entity_id in the file referencing
  `ura_energy_coordinator_` exists in the registry (script: collect ids from the JSON, diff against the registry).
  A broken reference shows up as a non-empty diff; a style-only regression would not, so the phone check below covers that.
- **Verify:** card count: sec 5 has 10 `stat` cards plus 1 markdown; sec 12 has 1 heading + 9 toggles + 3 number tiles.
- **Live (phone, Energy tab):**
  1. "Battery Plan" shows 4 drain rows and no yellow "not available" row.
  2. "Fill tonight" shows the effective % with "max 90% · N.N kWh need · sized" in green when R2 sized tonight, or
     "full cap" in blue / "no forecast" in orange. Cross-check against the strategy sensor attrs in more-info. If the
     headline and the max are equal while the source is `need`, the card is reading the wrong attr.
  3. "Last window" shows covered/green or short/red, matching `buffer_need_last_night` / `buffer_need_last_shortfall`.
  4. "Battery efficiency" shows "measured / 0.85" with green/yellow/red matching the sensor's `status`. Before the
     first monthly measure it shows "set 0.85" in neutral. Tapping opens the Battery Efficiency number.
  5. The footer has no export line today (winter). The line appears only when `peak_export_planned` or `dtg_desired` is true.
  6. Energy Controls: Smart Battery Fill full width at the top, Summer export toggle present, sliders/buttons for
     Max pre-peak fill, Fill safety margin (1.4) and Battery efficiency (0.85) all set values. Turn one and back,
     then confirm the entity state moved.
  7. CPU: open the Energy tab on the kiosk for 2 minutes. No visible re-render spin, and the browser task CPU stays in
     line with the pre-edit baseline (same check as the render-spin audit).

## 7. Non-goals

No changes outside the Energy view. No new sections, charts or apexcharts. No edits to `button_card_templates`. No
Now-view hero changes (the Battery Strategy hero still reads `state` only). No PWA (`/ura-v6`) changes; they get a
card if wanted.
