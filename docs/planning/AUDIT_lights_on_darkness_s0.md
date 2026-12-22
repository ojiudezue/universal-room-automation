# AUDIT: lights-on-when-dark, per room (TRAINING-CANDIDATES-1, step S0)

Run 2026-12-21 18:10 CST by ura-prober (read-only; both DBs opened `mode=ro`; no HA state changed).
Question: at Madrone, is "turn the light on when someone enters a dark room" already right per room (settings only), or does a room need calibration?

## Answer

**NO-GO on building calibration for this decision.** In every room that had enough events, URA's dark-gated turn-on was right: 2 of 273 ONs (0.7%) were switched off by a person who stayed in the room, and only 2 dark-room misses were found. The few off-by-hand events are people leaving. No room shows a lux value that separates right from wrong, because the wrong cases are not lux-driven. The measured window is short (about 5.6 days, not 14-30), and most rooms have too few events to say anything per room. That is itself the answer: per-room calibration cannot get 30 labelled outcomes a week in any room (max 51 ONs).

## Method and limits (read these)

- **Window:** 2026-12-14 11:12Z to 2026-12-20 00:38Z (about 5.6 days, family home). Home through 12-19 18:38 CST; away flapping from then (`house_state_log`, 12-20T00:38 `away`; timestamps there are UTC). **The 14-30 day window is not reachable:** the HA recorder keeps 7 days (`states` begins 2026-12-14 10:12Z; `RUNBOOK_recorder_excludes.md:10`), and manual on/off exists only there. The URA DB (`ura_activity_log`) holds only URA's own actions back to 2026-10-20, so it cannot say who switched a light off.
- **Rooms measured:** from `/config/.storage/core.config_entries` (domain `universal_room_automation`, entry_type `room`): rooms with `entry_light_action = turn_on_if_dark`, plus rooms with a non-empty `lights_on_entry_dark_only`. Dark-gated entities = `lights_on_entry_dark_only`, plus all `lights` when the room is `turn_on_if_dark` with no `lights_on_entry` list (rule from `automation.py:1855-1870` and `lighting/resolver.py`). Entities come from the config, not from names. Night lights are excluded (their gate is different: dusk or by-day opt-in, `automation.py:1822`).
- **Who did it:** `states.context_parent_id_bin` equals the URA mark `01K6RAWR1TE0000000000000A1` (`ura_context.py:44`) means URA. Other parent means another automation. No parent means manual (wall switch, app, voice). Same convention as the Wigton check.
- **ON event:** URA-marked off to on of a gated light, clustered within 5 s, within 30 s after an `occupancy_entry` row for that room (`ura_activity_log`).
- **Wrong-on (raw):** a non-URA on to off of a gated light within 600 s. **Wrong-on (strict):** raw, AND a room presence sensor (from the room's `occupancy/motion/mmwave/presence_sensors`) is still `on` 180 s after the off, i.e. the person stayed. Raw alone counts people leaving and flipping the switch, which is not a darkness error.
- **Missed-on:** an entry with no URA gated ON in 60 s, and a manual off to on of a gated light within 120 s after it.
- **Lux:** the room's configured lux sensor from the recorder where it is recorded; otherwise `environmental_data.illuminance` (5-minute cadence, keyed by config entry id). Four rooms' lux sensors are recorder-excluded (Study A, Kitchen, Master Bathroom, Master Closet; `RUNBOOK_recorder_excludes.md:36` and others), so those rows have up to 5 minutes of lux lag (`src=env_5min`).
- Scripts: scratchpad `probe3.py`, `an2.py` (`/private/tmp/claude-501/s/453826036758/scratchpad/`).

## Per-room table

ONs = URA turn-ons of the room's dark-gated lights on an entry. Wrong-on raw = off by hand within 10 min. Strict = person still there. Missed (dark) = manual turn-on within 2 min of an entry at lux below threshold with no URA ON.

| Room | Threshold (lx) | Entries | ONs | Wrong-on raw / strict | Missed (dark) | ON lux range; separating lux | Verdict |
|---|---|---|---|---|---|---|---|
| Kitchen Pantry | 20 | 53 | 51 | 14 (27%) / 1 (2%, lux 16) | 0 | 1-16; none (the one strict wrong is at 16, right ONs also reach 4) | SETTINGS OK |
| Master Bath Toilet | 20 | 53 | 50 | 3 / 0 | 1 (lux 4, daytime; unexplained, URA did not fire) | 1-14; none needed | SETTINGS OK |
| Master Closet (dark-only list) | 20 | 73 | 35 | 0 / 0 | 0 | 23 of 35 ONs read 40-1038 lx, above threshold (env 5-min lux, sensor not in recorder) | TOO FEW to judge darkness (lux lag or sensor reading light the closet itself; not a threshold question) |
| Kitchen Hallway | 5 | 95 | 18 | 0 / 0 | 0 | 0 | SETTINGS OK |
| Game Room (dark-only list) | 20 | 63 | 20 | 7 / 1 (lux 0, not a darkness error) | 0 | 0-194 (4 ONs at 44-194 read above threshold) | SETTINGS OK |
| Study A Closet | 20 | 15 | 14 | 0 / 0 | 0 | 0 | SETTINGS OK |
| Kitchen (dark-only list) | 5 | 104 | 14 | 4 / 0 | 0 (one entry at 1806 lx turned on by hand, not dark) | 0; two ONs at 100 and 177 (5-min lux lag) | SETTINGS OK |
| Master Bathroom | 15 | 75 | 11 | 1 / 0 | 1 (19.7 lx vs 15, daytime) | 0-100 | TOO FEW (one miss at 19.7 would mean threshold 20-25; one event, no change) |
| Laundry | 20 | 26 | 10 | 0 / 0 | 0 | 1-14 | SETTINGS OK (10 ONs) |
| Powder (dark-only list) | 20 | 16 | 16 | 16 / 0 (all people leaving) | 0 | 1-26 (3 ONs at 24-26 read above threshold) | TOO FEW (16 ONs) |
| Stair Closet | 20 | 8 | 8 | 5 / 0 | 0 | 1-12 | TOO FEW |
| Butler Pantry | 20 | 17 | 7 | 0 / 0 | 0 | 0-142 (2 above threshold) | TOO FEW |
| AV Closet (dark-only list) | 20 | 10 | 7 | 0 / 0 | 0 | 0-255 | TOO FEW |
| Laundry Closet | 20 | 10 | 6 | 0 / 0 | 0 | 0 | TOO FEW |
| Guest Bedroom 2 Bathroom | 20 | 7 | 4 | 0 / 0 | 0 | 2 | TOO FEW |
| Guest Bedroom 1 Closet | 20 | 4 | 2 | 0 / 0 | 0 | 0 | TOO FEW |
| Study A (dark-only: pucks) | 15 | 60 | 0 | 0 / 0 | 0 | 11 entries had lux 3.8-6.5 (below 15) yet the pucks never turned on, by URA or by hand | TOO FEW / unexplained: the dark-only pucks fired 0 times in 5.6 days; the room's other light entities show ONs under other automations' contexts, so this room may not be driven by this path at all. Not a threshold question; recommend a one-off look, not calibration |
| Guest Bedroom 2 Hallway | 20 | 90 | 0 | 0 / 0 | 0 | no lux sensor configured (sun fallback applies); 0 ONs in 90 entries | TOO FEW / unmeasurable (no lux reading) |
| Dining Room, Exercise Room, Exercise Room Closet, Up Guestbedroom Closet | 20 | 0-3 | 0 | 0 / 0 | 0 (Exercise Room Closet: 1 manual ON at 31719 lx, not dark) | n/a | TOO FEW |

Totals: 273 ONs; raw wrong-on 50 (18.3%); strict wrong-on 2 (0.7%); missed in the dark 2 (both daytime, one marginal at 19.7 vs 15); manual turn-ons in bright rooms 2 (1806 and 31719 lx; a person wants light anyway, nothing to learn).

Earlier `AUDIT_training_candidates.md` R1 said 8.1% of ONs undone within 10 min, house-pooled, from the recorder over 7 days including all light/switch types. This probe's 18.3% raw is higher because it covers only the dark-gated rooms and counts a person leaving as an off; with presence taken into account the real error is 0.7%.

## Falsification checks

- "Wrong-on is mostly people leaving": checked by looking at the room's own presence sensor 180 s after each manual off (`occ180`). 48 of 50 raw offs had the room already empty. If most had been occupied, the strict count would equal raw; it does not.
- "URA marks every write": Study A's dark-only pucks show 0 URA-marked ONs and the room's other lights change under other automations' parent contexts, so the mark-based count cannot see Study A's ONs. Study A is therefore unmeasured, not clean.
- Lux readings above the threshold at ON time (Master Closet, Game Room, Powder, Kitchen) show the lux at decision time is not always what the 5-minute or last-change reading says; those rooms' separating lux cannot be derived from this data.

## Overall GO / NO-GO

**NO-GO.** The decision is already right where it can be measured (99.3% by the strict count), settings suffice, and no room reaches the volume (30 labelled outcomes a week) that a one-week calibration needs: the largest room has 51 ONs in 5.6 days, and only 3 rooms are above 30 ONs. The two follow-ups are not calibration: (1) Study A dark-only pucks never fire (card a one-off diagnosis); (2) Master Closet ONs read 40-1038 lx on a dark-only light (check whether that lux sensor sees its own closet light).

Next candidate per the card: perimeter single-camera alerts.
