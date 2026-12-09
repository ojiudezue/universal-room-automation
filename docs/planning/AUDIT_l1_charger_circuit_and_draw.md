# AUDIT: L1 charger (Garage A Moes plug bank) - which SPAN circuit, and is the car drawing?

Probe run Mon 2026-12-07 03:39 CST (the brief said ~10:30 CST; the host clock reads 03:39 CST). Read-only. Source: `ssh ha`, `/config/home-assistant_v2.db` opened `mode=ro`, plus `/config/.storage/core.entity_registry`. HA MCP was not used. All times CST.

## Answer
- **Circuit: `sensor.span_panel_subpanel_power`** (unique_id `span_nj-2326-0099c_95d568c362f14dceae78970f7763d9c5_power`). The house total `sensor.span_panel_current_power_2` (same panel, 0099c) steps with it.
- **No dedicated meter exists.** It is the whole subpanel feed (baseline about 0.5-0.9 kW), so only the delta is usable.
- `sensor.span_panel_garage_a_evse_power` reads 0.0 W throughout (mean 0.33 W). It does not measure these plugs.
- `sensor.span_panel_garage_b_evse_power` is a separate unit at 32-190 W.
- Typical draw when the car is charging: about +1.35 to +1.4 kW (subpanel 0.6-0.8 kW rising to about 2.0-2.2 kW). That is one car on one socket, consistent with `L1_ESTIMATED_POWER_W` = 1440 W (energy_const.py:1845) and `DP_CHARGER_RATE_L1_KW` = 1.4 (energy_const.py:2590).

## Evidence

### Data window
`states` only reaches back to 11-29 (about 8 days). The 30 days asked for are not in the table.

### Socket transitions
- Sockets 1 and 2 switch together: 63 transitions in the window (socket 1).
- Sockets 3 and 4 never changed. They have been on since 11-29 16:29 and are not chargers.
- The 24-hour schedule is visible: on 00:00, off about 05:00, on 09:00, on about 13:00, off 17:00.

### Per-circuit step test
- 41 transitions had at least 5 clean minutes on each side.
- I scored all 38 circuit meters plus `current_power` and `current_power_2`, comparing 10-minute time-weighted means before and after.
- Only `subpanel_power` (and `current_power_2`, which contains it) shows a step. No individual circuit does.
- Across all 41 clean transitions the mean on-step is only +150 W. Most socket-on events show no step because the car was not plugged in.
- Count of socket-on or socket-off transitions with a step of at least 800 W on `subpanel_power`: 2 on, 2 off. A hand check of the plugged-in events (below) finds 3 clean on-steps and 3 off-drops.

### Plugged-in events
Plugged-in window per `binary_sensor.garage_a_2025_cx_90_phev_preferred_plugged_in` (on 11-29 16:18 to off 11-30 17:04):

| Event | subpanel W before -> after |
|---|---|
| 11-29 16:18 plug-in | 819 -> 2326 |
| 11-29 17:00 sockets off | 2803 -> 950 |
| 11-30 02:23 sockets on | 837 -> 2197 |
| 11-30 07:13 sockets off | 1803 -> 518 |
| 11-30 13:03 sockets on | 662 -> 2004 |
| 11-30 16:52 car's own charging switch off | 1480 -> 617 |

- 11-30 30-minute means hold a flat plateau of 2.0-2.25 kW from 02:30 to 07:00 and from 13:00 to 16:30, against 0.55-0.9 kW baseline.
- The 11-29 17:00 off-drop (2803 -> 950) is a drop of about 1.85 kW, which includes the 17:00 pool-pump step (pool_power 402 -> 22). The load is flat at about 2.0 kW during charging, so about 1.4 kW is the car and the rest is other loads.
- **Unexplained step:** 11-29 13:07 shows +480 W with the car unplugged (plugged_in off since 12:35). Cause unknown.
- **Unexplained step:** 12-01 09:00 on and 09:04 off show +1.2 kW and -1.3 kW with the car unplugged. Cause unknown. These two events are the main caveat on a pure subpanel-step test.

### Car (Mazda CX-90, platform `mazda_cs`)
Entities (registry):
- `binary_sensor.garage_a_2025_cx_90_phev_preferred_plugged_in`
- `sensor.garage_a_2025_cx_90_phev_preferred_charge_level`
- `sensor.garage_a_2025_cx_90_phev_preferred_remaining_charging_time_ac`
- `sensor.garage_a_2025_cx_90_phev_preferred_remaining_quick_charge_time`
- `switch.garage_a_2025_cx_90_phev_preferred_charging`

There is no charge-power entity. The car's `charging` switch tracks the actual charge: on 00:01-00:08, 02:26-07:16 and 13:06-16:52 on 11-30.

Charge level while the sockets were on and the car was plugged in:
- 6% (11-29 17:05) -> 48% (11-30 07:16) -> 80% (11-30 16:52). It was charging and rising.

Since 11-30 17:04 the car has been unplugged. The `plugged_in` flap at 12-01 11:47 ends `off`.
- Sockets were on for many hours afterwards, but the charge level only fell (71 -> 14%).
- The subpanel showed no step. Examples:
  - 12-02 01:00-05:00: 668 -> 490.
  - 12-06 00:00-02:33: 901 -> 872.
  - 12-07 00:00: 799 -> 786.

### Now (03:39 CST)
- Sockets 1 and 2: on (since 03:24:08 and 03:24:09).
- `subpanel_power` 655.8 W; `current_power_2` 1088.5 W; `garage_a_evse_power` 0.0 W.
- Mazda `plugged_in` off (since 12-06 16:53) and `charging` switch off. Charge level 14% (12-06 17:11).
- `sensor.ura_energy_coordinator_ev_charging_status` = `charging` (03:38:51). Its attributes show the `garage_a` bay as `status: Standby`, `charging: false`, `power: 0.0`, `energy_status: offpeak_proactive_on`.
- The plug entries `switch.smartplug_moes_wifi_garagealeftfront_socket_1` and `_2` carry `self_modulates: false`.

### Does URA call it Charging only because a socket is on? Yes.
- `energy_pool.py:4770-4779`: `estimated_power = _measured_power if sensor else (1440 if is_on else 0)`.
- `energy_pool.py:4800`: `charging = is_on and not paused and assume_charging_when_on` (default True).
- Status flips `charging` within about 20 s of every socket-on (e.g. 12-07 00:00, 12-05 00:00, 12-01 09:00), regardless of the car. It also did so during the 12-01 to 12-07 unplugged period. The `charging` state in the sensor history shows no sign of consulting the car or a power meter.
- `plug_config.power_entity` is supported (energy_pool.py:4755-4770) but unset for these plugs (the est-power attribute is 1440 on switch status).

## How to tell drawing from merely enabled
- **Best signal:** Mazda `plugged_in` = on AND `switch...charging` = on (charge level rising, or `remaining_charging_time_ac` finite).
- **Power corroboration:** `sensor.span_panel_subpanel_power` is at least +1.2 kW above its trailing 30-minute baseline (about 0.5-0.9 kW) while a socket is on. The subpanel alone is ambiguous (two unexplained +1.2 kW events on 12-01 09:00-09:04 with the car unplugged), so combine it with the plug sensor.
- The sockets being on proves nothing. Almost every socket-on window from 12-02 to 12-07 (car unplugged) shows no subpanel step (the 12-01 09:00 window is the exception).
- Wiring suggestion (not done, read-only): set `power_entity` = `sensor.span_panel_subpanel_power` per plug, but its baseline is unscaled, so a delta-vs-baseline computation is needed. Gating the `charging` flag on Mazda `plugged_in` is the cleaner fix. No change was made.

## Limits
- History only covers 8 days.
- Only one car plug-in (11-29 to 11-30) fell in the window, so n is 3 clean on-steps and 3 off-drops.
- Is the garage L1 plug bank on the subpanel feed? Inferred from the step only; no wiring or registry evidence.
- Falsifier I went and got: the same 3+3 steps absent when the car was unplugged (verified for 12-02 to 12-07), but present twice on 12-01 09:00-09:04 (unexplained).
