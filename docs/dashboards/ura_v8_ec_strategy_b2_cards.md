# ura-v8 Energy view: EC strategy Build 2 cards

Status: **STAGED, not saved** (2026-12-05). Spec: `docs/planning/PLANNING_ec_strategy_dashboard_ura_v8.md`.
Live base backup: `docs/dashboard-prototypes/ura-v8-backups/20261205T012355_pre_ec_strategy_b2.json` (819,949 bytes, parses).
Proposed full config: `docs/dashboard-prototypes/ura-v8-backups/20261205T012355_proposed_ec_strategy_b2.json`.
Energy-view diff: `docs/dashboard-prototypes/ura-v8-backups/20261205T012355_proposed_diff.md`.

Apply with `lovelace/config/save` (url_path `ura-v8`) using the proposed file's `data.config`, in one save. Rollback:
save the backup's `data.config` the same way. Never write `.storage/lovelace.ura_v8` while HA runs.

## Entity resolution (registry by unique_id, `core.entity_registry` read 2026-12-05, HA 2026.11.3, URA v5.108.48)

| Role | unique_id | entity_id | Registry name | Live state |
|---|---|---|---|---|
| Strategy sensor | `universal_room_automation_battery_strategy` | `sensor.ura_energy_coordinator_battery_strategy` | — | self_consumption |
| Smart Battery Fill (merged R1/R2 switch) | `universal_room_automation_energy_buffer_need` | `switch.ura_energy_coordinator_size_overnight_grid_fill` | Smart Battery Fill | on |
| Summer Peak Export | `universal_room_automation_energy_peak_export` (`switch.py` `_ec_switch_factory` → `{DOMAIN}_energy_{suffix}`, suffix `peak_export`) | `switch.ura_energy_coordinator_summer_peak_export` | Summer Peak Export | off |
| Battery Efficiency number | `universal_room_automation_energy_battery_rte` (`_ECKnobNumber` → `{DOMAIN}_{CONF_ENERGY_BATTERY_RTE}`) | `number.ura_energy_coordinator_battery_efficiency` | Battery Efficiency | 0.85 (0.70-0.98, step 0.01) |
| Battery Efficiency Measured | `universal_room_automation_energy_battery_efficiency_measured` | `sensor.ura_energy_coordinator_battery_efficiency_measured` | Battery Efficiency Measured | 0.855, status ok |
| Fill Safety Margin | `universal_room_automation_energy_buffer_need_margin` | `number.ura_energy_coordinator_overnight_fill_margin` | Fill Safety Margin | 1.4 |
| Max Pre-Peak Fill | `universal_room_automation_energy_peak_buffer_target` | `number.ura_energy_coordinator_peak_buffer_target` | Max Pre-Peak Fill | 90 |
| Retired very_poor drain | `universal_room_automation_energy_offpeak_drain_very_poor` | — (only in `deleted_entities`) | — | migration ran |
| Retired R1 switch | `universal_room_automation_energy_prepeak_preserve` | — (only in `deleted_entities`) | — | migration ran |

All 57 `*.ura_energy_coordinator_*` ids referenced by the proposed file exist in the active registry; none are disabled.

## Live render of the new cards (templates run under node against live states, 2026-12-05)

| Card | colour | v | s |
|---|---|---|---|
| Fill tonight | green | 46% | max 90% · 9.6 kWh need · sized |
| Last window | green | covered | sized 54× tonight |
| Battery efficiency | green (icon `mdi:battery-check` from the sensor) | 0.85 / 0.85 | ok · 30 d · 2026-12-03 |
| Footer (HA `/api/template`) | — | `<small>EV TOU pause will engage; battery holds</small>` (no export line, winter) | forced `dtg_desired=true, stop 35`: `… <br>📤 **Peak export** on · stops at 35% · <small>summer_peak_plan</small>` |

## Cards as built
### Fill tonight
```json
{
  "type": "custom:button-card",
  "template": "stat",
  "entity": "sensor.ura_energy_coordinator_battery_strategy",
  "name": "Fill tonight",
  "icon": "mdi:transmission-tower-import",
  "variables": {
    "color": "[[[ var s=entity.attributes.window_forecast_source; return s==='need' ? 'green' : (s==='cap_window' ? 'blue' : (s==='forecast_missing' ? 'orange' : 'neutral')); ]]]"
  },
  "custom_fields": {
    "v": "[[[ var t=entity.attributes.peak_buffer_target; return (t===null||t===undefined)?'—':t+'%'; ]]]",
    "s": "[[[ var a=entity.attributes; var t=''; if(a.peak_buffer_target_operator!=null) t='max '+a.peak_buffer_target_operator+'%'; var k=a.window_net_load_forecast_kwh; if(k!=null&&!isNaN(Number(k))) t+=(t?' · ':'')+Number(k).toFixed(1)+' kWh need'; var s=a.window_forecast_source; if(s!=null){ var L={need:'sized',cap_window:'full cap',forecast_missing:'no forecast'}; t+=(t?' · ':'')+(L[s]||String(s).replace(/_/g,' ')); } return t; ]]]"
  },
  "grid_options": {
    "columns": 6,
    "rows": "auto"
  }
}
```
### Last window
```json
{
  "type": "custom:button-card",
  "template": "stat",
  "entity": "sensor.ura_energy_coordinator_battery_strategy",
  "name": "Last window",
  "icon": "mdi:battery-clock",
  "variables": {
    "color": "[[[ var a=entity.attributes; var n=a.buffer_need_last_night, f=a.buffer_need_last_shortfall; if(f&&f.window_start&&(!n||!n.window_start||Date.parse(f.window_start)>=Date.parse(n.window_start))) return 'red'; return n ? 'green' : 'neutral'; ]]]"
  },
  "custom_fields": {
    "v": "[[[ var a=entity.attributes; var n=a.buffer_need_last_night, f=a.buffer_need_last_shortfall; if(f&&f.window_start&&(!n||!n.window_start||Date.parse(f.window_start)>=Date.parse(n.window_start))) return 'short '+f.shortfall_kwh+' kWh'; return n ? 'covered' : '—'; ]]]",
    "s": "[[[ var a=entity.attributes; var c=a.buffer_need_sized_evaluations_tonight; var t=(c==null)?'':'sized '+c+'× tonight'; var n=a.buffer_need_last_night; if(n&&n.alerted) t+=(t?' · ':'')+'alert sent'; return t; ]]]"
  },
  "grid_options": {
    "columns": 6,
    "rows": "auto"
  }
}
```
### Battery efficiency
```json
{
  "type": "custom:button-card",
  "template": "stat",
  "entity": "sensor.ura_energy_coordinator_battery_efficiency_measured",
  "name": "Battery efficiency",
  "icon": "[[[ return entity.attributes.icon || 'mdi:battery-sync'; ]]]",
  "variables": {
    "color": "[[[ var s=entity.attributes.status; return s==='ok' ? 'green' : (s==='watch' ? 'yellow' : (s==='drifted' ? 'red' : 'neutral')); ]]]"
  },
  "custom_fields": {
    "v": "[[[ var n=states['number.ura_energy_coordinator_battery_efficiency']; var set=n?Number(n.state):NaN; if(isNaN(set)) set=Number(entity.attributes.setting); var m=Number(entity.state); var ss=isNaN(set)?'—':set.toFixed(2); if(entity.state==null||entity.state==='unknown'||entity.state==='unavailable'||isNaN(m)) return 'set '+ss; return m.toFixed(2)+' / '+ss; ]]]",
    "s": "[[[ var a=entity.attributes; var t=a.status ? String(a.status) : 'not measured yet'; if(a.measured_days!=null&&!isNaN(Number(a.measured_days))) t+=' · '+Math.round(Number(a.measured_days))+' d'; if(a.measured_at) t+=' · '+String(a.measured_at).slice(0,10); return t; ]]]"
  },
  "tap_action": {
    "action": "more-info",
    "entity": "number.ura_energy_coordinator_battery_efficiency"
  },
  "grid_options": {
    "columns": 6,
    "rows": "auto"
  },
  "triggers_update": [
    "number.ura_energy_coordinator_battery_efficiency"
  ]
}
```
### Footer markdown (sec 5, full content)
```json
{
  "type": "markdown",
  "content": "{% set a = states.sensor.ura_energy_coordinator_battery_strategy.attributes %}{% if a.threshold_warning %}⚠️ **{{ a.threshold_warning }}**<br>{% endif %}<small>{{ (a.next_decision_boundary or {}).get('expected_action','') }}</small>{% if a.peak_export_planned or a.dtg_desired %}<br>📤 **Peak export** {{ 'on' if a.dtg_desired else 'planned' }}{% if a.dtg_stop_level is not none %} · stops at {{ a.dtg_stop_level }}%{% endif %} · <small>{{ a.peak_export_reason or a.dtg_reason or '' }}</small>{% endif %}",
  "grid_options": {
    "columns": "full",
    "rows": "auto"
  }
}
```
### Energy Controls: Smart Battery Fill
```json
{
  "type": "tile",
  "entity": "switch.ura_energy_coordinator_size_overnight_grid_fill",
  "name": "Smart Battery Fill",
  "features_position": "inline",
  "features": [
    {
      "type": "toggle"
    }
  ],
  "grid_options": {
    "columns": 12
  }
}
```
### Energy Controls: Summer export
```json
{
  "type": "tile",
  "entity": "switch.ura_energy_coordinator_summer_peak_export",
  "name": "Summer export",
  "features_position": "inline",
  "features": [
    {
      "type": "toggle"
    }
  ],
  "grid_options": {
    "columns": 6
  }
}
```
### Energy Controls: Max pre-peak fill
```json
{
  "type": "tile",
  "entity": "number.ura_energy_coordinator_peak_buffer_target",
  "name": "Max pre-peak fill",
  "features": [
    {
      "type": "numeric-input",
      "style": "slider"
    }
  ],
  "grid_options": {
    "columns": 12,
    "rows": 2
  }
}
```
### Energy Controls: Fill safety margin
```json
{
  "type": "tile",
  "entity": "number.ura_energy_coordinator_overnight_fill_margin",
  "name": "Fill safety margin",
  "features": [
    {
      "type": "numeric-input",
      "style": "slider"
    }
  ],
  "grid_options": {
    "columns": 6,
    "rows": 2
  }
}
```
### Energy Controls: Battery efficiency
```json
{
  "type": "tile",
  "entity": "number.ura_energy_coordinator_battery_efficiency",
  "name": "Battery efficiency",
  "features": [
    {
      "type": "numeric-input",
      "style": "buttons"
    }
  ],
  "grid_options": {
    "columns": 6,
    "rows": 2
  }
}
```


## Saved 2026-12-05

Saved via `lovelace/config/save` (url_path `ura-v8`) after an orchestrator review. Live matched the backup at save time. Review fix: the footer guard is `a.get('dtg_stop_level') is not none`, because `a.dtg_stop_level` is Undefined when the attribute is missing, and an Undefined value is not none. Re-grep after save: `off_peak_drain_very_poor` 0, `keep_charge_for_planned_refill` 0, `"Peak Buffer Target"` 0. Rollback: save `ura-v8-backups/20261205T012355_pre_ec_strategy_b2.json` `data.config` the same way. Phone and kiosk checks (plan §6 live items) are left to the operator.
