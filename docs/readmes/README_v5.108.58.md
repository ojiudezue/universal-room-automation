# v5.108.58 — Bathroom fan stuck-sensor loop, camera recovery note, presence diagnostics refresh, NM agent echoes

**Cards:** HUMIDITY-FAN-STUCK-DWELL-LOOP-1, CAMERA-STREAM-RECOVERY-LOW-MISSING-1, PRESENCE-DIAG-SENSOR-FROZEN-1,
NM-INBOUND-IGNORE-AGENT-PREFIX-1 (all Tier 1). The last three are the reviewed overnight bundle
`candidate/overnight-1211` (built 12-01/12-02, merged clean into develop 12-13).

## What

- **Humidity fan: a stuck occupancy sensor no longer cycles the fan all night** (HUMIDITY-FAN-STUCK-DWELL-LOOP-1).
  Master Bathroom 2026-12-13: the invisoutlet PIR and radar froze ON 00:09-15:48. The occupancy-dwell
  trigger started the fan, the 60-min max-runtime cap stopped it, the cap suppression released at once
  (humidity 57 % <= OFF 62 %) and dwell re-fired ~30 s later, every hour. Two changes in
  `automation.py` `handle_humidity_based_fan_control`:
  1. `dwell_satisfied` also requires `not self._humidity_cap_awaits_vacancy`: after a cap, dwell waits
     for one raw-sensor OFF (the latch no-humidity rooms already used). Absolute and spike triggers unchanged.
  2. The dwell raw-sensor loop skips sensors in the room's `SensorExclusionSet` (P22 continuous-on,
     D2 duty-cycle, chatter). Loki shows P22 excluded both sensors at 04:09 that night, but dwell read
     the raw HA state. Fail-open to raw behaviour if the set is absent.
- **Camera recovery LOW survives a restart** (CAMERA-STREAM-RECOVERY-LOW-MISSING-1). The S2 hold-page latch
  is persisted, so a restart mid-outage still sends the recovery LOW; review fixes stop the latch muting a
  fresh HIGH and stop an owed LOW re-persisting its latch.
- **Presence diagnostics sensor no longer freezes** (PRESENCE-DIAG-SENSOR-FROZEN-1). It re-writes on every
  presence refresh; its attributes are excluded from the recorder (review M1).
- **NM ignores Homelab agent echoes** (NM-INBOUND-IGNORE-AGENT-PREFIX-1). Inbound texts with the agent
  prefix get no reply; long or multi-line unknowns get no help reply, except during a live alert.

## Config change applied 12-13 (not code)

Master Bedroom `room_media_player` repointed from the deleted `media_player.master_bedroom_sonos_2` to
`media_player.master_bedroom_sonos` via the options flow (MB-SONOS-DELETED-ENTITY-REFS-1, part 1). Unblocks
arrival music (ARRIVAL-ENGINE-S8-1). Part 2 (`nm_tts_speakers[0]` on the Coordinator Manager) NOT applied:
the only UI path runs through the NM persons step, which defaults every field blank and would overwrite
the chosen person's saved delivery details. Spoken alerts are disabled, so the dead entry is latent.

## Tests

`test_bathroom_exhaust_occupancy_and_resend.py` (+2: `test_stuck_raw_sensor_does_not_refire_dwell_after_cap_in_humidity_room`,
`test_dwell_ignores_raw_sensor_excluded_as_stuck`, each mutation-drilled red then restored);
humidity/fan/exhaust files 639 passed. Bundle: `test_camera_hold_page_persist.py`,
`test_presence_diag_sensor_live_refresh.py`, NM inbound tests, `test_transit_protect_sourced.py` anchor.

## Validated 2026-12-13 (restart 21:29:27, up 21:33:02 CST, house home_night throughout)

| Criterion | Result | Evidence |
|---|---|---|
| Release installed | PASS | `update.universal_room_automation_update` installed v5.108.58; HA config check `valid` |
| Clean boot | PASS | Loki URA ERROR/Traceback since 21:29:30: 3 lines, all shutdown-time (`write worker is closed` x2, `Executor shutdown has been called`); none after start. 343 URA entities, 3 unavailable |
| House state survives restart | PASS | `sensor.universal_room_automation_house_state` home_night before and after |
| Presence diag refreshes | PASS | `sensor.ura_presence_coordinator_presence_diagnostics` last_updated 03:33:10Z -> 03:33:26Z within 16 s |
| Speaker repoint | PASS | stored `room_media_player` = `media_player.master_bedroom_sonos`; Loki `master_bedroom_sonos_2` lines: 62 today pre-restart, last 20:28, 0 since 21:33. (The 20:20/20:28 lines suggest music_following held the old id until restart; not confirmed.) |
| Humidity fan cap/stuck behaviour | PENDING (organic) | Needs a max-runtime cap with a raw sensor still ON, or a P22/D2-excluded sensor in a fan room. Proven in-suite (two tests, both mutation-drilled red). Discriminator: no URA fan turn_on within 5 min after `humidity_fan_max_runtime_exceeded` while the raw sensor is ON |
| Camera recovery LOW across restart | PENDING (organic) | Needs a panel-camera outage spanning a restart; in-suite `test_camera_hold_page_persist.py` |
| NM ignores agent echoes | PENDING (organic) | Needs a HomeLab-prefixed inbound text; in-suite NM inbound tests |

Suite: name-diff vs v5.108.57 clean except `test_ec_restore_per_step_timeout.py::test_total_budget_skips_tail_without_running_it`
(failed once under xdist; passed 4/4 isolated; release touches no energy/restore code), judged a timing flake.

## Live validation (prospective, as written pre-deploy)

- **Humidity fan:** no URA fan turn_on within 5 min after a `humidity_fan_max_runtime_exceeded` log line
  while a raw sensor is still ON; no dwell turn_on attributed to a sensor in the room's stuck set.
  Normal shower runs still start on humidity >= 72 %.
- **Speaker repoint:** Loki stops logging `room_media_player media_player.master_bedroom_sonos_2 not found`.
- **Presence diag:** the sensor's last_updated advances with presence runs; recorder rows carry no attributes.
- **Camera:** next panel-camera outage spanning a restart sends exactly one LOW on recovery.
- **NM:** no reply to HomeLab-prefixed inbound texts.
