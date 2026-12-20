# Wigton switch walk: recorder match (read-only probe)

Probed 2026-12-20 06:54 CST. Source: Wigton `/config/home-assistant_v2.db` (read-only), `core.entity_registry`, `core.device_registry`, `core.config_entries`. Window: 72 h ending 2026-12-20 ~06:55 CST. All times CST.

## Answer

- **A walk-like burst exists: 2026-12-19 (Sat) 17:07:02 to 18:28:41 CST (Burst A).** 53 presses across 26 distinct inputs in 26 groups (groups split at gaps of 20 s or more). Two things do not fit the sheet exactly: gaps between rooms run 1 to 17 min (not 30 s), and several 2-3 press groups are same-switch on/off pairs. Treat it as a probable slow walk, NOT confirmed. The household's written list is needed to confirm.
- **Burst B: 2026-12-19 20:12:05 to 20:17:34.** 23 presses across 13 inputs, all Master suite, powder room and scullery, presses 1 to 15 s apart. Could be a second pass, a test, or normal use. Unknown.
- Ambient use is mixed in: the house is lived in, so some presses in Burst A may be ordinary use rather than the walk.
- Mass events (many inputs flipping through unavailable/unknown at the same second) are HA or Shelly reconnects, not presses, and are excluded: 12-19 12:19:30, 12:24:20, 16:58:50, 17:02:30, and 12-20 00:41 to 00:42 (restart moments derived from rows with unavailable/unknown state). Method: a press = a state change between on/off (binary_sensor) or a new event (event entity), previous state not unavailable; same-entity changes within 3 s collapsed to one row.
- 116 shelly input entities by registry (unique_id `...-input:N...`, platform shelly, binary_sensor/event). 34 are Shelly 2PM Gen4 inputs (17 devices x 2 channels). 59 of 116 fired in the 72 h window (excluding mass events), 26 of them inside Burst A, 57 never fired (list at bottom; many are the unwired second input of a dimmer, `event.*_input_1`).
- 2PM note: each 2PM channel is its own sub-device in the device registry (no name, no area), but the relay for channel N is matched by MAC and channel (`switch:N` unique_id), so the table shows the relay driven and the URA room that references it.

## Confidence by room (Burst A, name + URA config evidence)

Confident (named dimmer/mini devices, area assigned, URA room references the relay, plus time fit): Kitchen 17:13:54-55 (two devices, both Kitchen); Master Bathroom 17:41:43-45 (three shower/bath minis pressed 1 s apart, then again 17:42:03-06); Chinenye Room 17:47:09 and 17:55:30 (Chinny can lights); Gym 18:09:19 (gym can lights, 2PM df87fc ch0 also in the Gym URA room); Laundry 18:22:39; Game room 18:24:57-58; Media Room 18:25:45-18:26:33; Up Guest Bedroom 18:26:32; Kelechi room 18:28:41 (KC room dimmer).
Good guess: Powder room 17:07, 17:22, 18:18 (named mini devices; no URA room); Front Hall way 18:07:04 (named); Formal Living Room 18:13:51 (named; no URA room).
Guess only (unnamed 2PM, URA room hint only): 1020baff6c48 ch0+ch1 presses (17:24:24-31, 17:55:22, 18:27:40/18:28:10) map to URA "Chinenye Room"; 1020baff4864 ch1 at 18:17:01 maps to "Study"; ccba97e086b0 ch1 at 18:24:57 maps to "Game room". Unmatched to any URA room and unnamed: 2PM ccba97ddce48 both channels (18:03:11), 2PM 98a316732364 ch0 (18:04:25, 18:28:00/06). Master Bedroom: dimmer master can lights pressed 17:21:25, 17:41:09/24 and 18:22:15, but those come out of sequence with the master bath group (17:41), so ordering by room is uncertain.

## Hint column caveat

"URA room(s) referencing relay" lists URA room entries whose lights/switch lists include the relay entity (config_entries, domain universal_room_automation). It is blank when no URA room lists it, which does not mean the switch is unmapped, only that the URA config does not reference it. Rooms named in the household sheet but not seen in any burst: Study (only 2PM 4864 ch1), Down Guest Bedroom and hallway, Grandma Room, Formal Dining, Living Room, Master Bedroom (partly). Their inputs are in the never-fired list below.

## Ordered tables

### Burst A (best): 2026-12-19 17:07 to 18:29

| grp | time CST (MM-DD HH:MM:SS) | input entity (x = raw transitions within 3s) | device (model / name / area) | ch | relay driven | URA room(s) referencing relay |
|---|---|---|---|---|---|---|
| 1 | 17:07:02 | `shelly1pmminig4_a085e3c418d8_input_0` | Shelly 1PM Mini Gen4 / Shelly 1PM mini g4 powder room light / area Powder room | 0 | `switch.shelly1pmminig4_a085e3c418d8` | - |
| 2 | 17:13:23 | `shelly1pmminig4_a085e3c418d8_input_0` | Shelly 1PM Mini Gen4 / Shelly 1PM mini g4 powder room light / area Powder room | 0 | `switch.shelly1pmminig4_a085e3c418d8` | - |
| 3 | 17:13:54 | `kitchen_shelly_dimmer_mini_g4_main_kitchen_can_lights_input_0` | Shelly Dimmer Gen4 US / Shelly dimmer mini g4 main kitchen can lights / area Kitchen | 0 | `light.shellydimmerg4us_acebe6ed63e0` | Kitchen |
| 3 | 17:13:55 | `shelly1pmminig4_d885acf0a1f8_input_0` | Shelly 1PM Mini Gen4 / Shelly 1PM mini g4 Main Kitchen / area Kitchen | 0 | `switch.shelly1pmminig4_d885acf0a1f8` | Kitchen |
| 4 | 17:21:25 | `shellydimmerg4us_acebe6e99ab0_input_0` | Shelly Dimmer Gen4 US / Shelly dimmer g4 master can lights / area Master Bedroom | 0 | `light.shellydimmerg4us_acebe6e99ab0` | Master Bedroom |
| 5 | 17:22:22 | `shelly1pmminig4_a085e3bfbe48_input_0` | Shelly 1PM Mini Gen4 / Shelly 1PM mini g4 powder room fan / area Powder room | 0 | `switch.shelly1pmminig4_a085e3bfbe48` | - |
| 6 | 17:24:24 | `shelly2pmg4_1020baff6c48_input_1` | Shelly 2PM Gen4 / shelly2pmg4-1020baff6c48 | 1 | `switch.shelly2pmg4_1020baff6c48_output_1` | Chinenye Room |
| 6 | 17:24:29 | `shelly2pmg4_1020baff6c48_input_0` x2 | Shelly 2PM Gen4 / shelly2pmg4-1020baff6c48 | 0 | `switch.shelly2pmg4_1020baff6c48_output_0` | Chinenye Room |
| 6 | 17:24:30 | `shelly2pmg4_1020baff6c48_input_1` x2 | Shelly 2PM Gen4 / shelly2pmg4-1020baff6c48 | 1 | `switch.shelly2pmg4_1020baff6c48_output_1` | Chinenye Room |
| 7 | 17:41:09 | `shellydimmerg4us_acebe6e99ab0_input_0` | Shelly Dimmer Gen4 US / Shelly dimmer g4 master can lights / area Master Bedroom | 0 | `light.shellydimmerg4us_acebe6e99ab0` | Master Bedroom |
| 7 | 17:41:24 | `shellydimmerg4us_acebe6e99ab0_input_0` | Shelly Dimmer Gen4 US / Shelly dimmer g4 master can lights / area Master Bedroom | 0 | `light.shellydimmerg4us_acebe6e99ab0` | Master Bedroom |
| 7 | 17:41:43 | `shelly1pmminig4_d885acf09018_input_0` | Shelly 1PM Mini Gen4 / Shelly 1PM mini g4 Right master shower / area Master Bathroom | 0 | `switch.shelly1pmminig4_d885acf09018` | Master Bathroom |
| 7 | 17:41:44 | `shelly1pmminig4_d885acf08330_input_0` | Shelly 1PM Mini Gen4 / Shelly 1PM mini g4 left master shower / area Master Bathroom | 0 | `switch.shelly1pmminig4_d885acf08330` | Master Bathroom |
| 7 | 17:41:45 | `shelly1pmminig4_d885acf03eac_input_0` | Shelly 1PM Mini Gen4 / Shelly 1PM mini g4 master bath / area Master Bathroom | 0 | `switch.shelly1pmminig4_d885acf03eac` | Master Bathroom |
| 7 | 17:42:03 | `shelly1pmminig4_d885acf09018_input_0` | Shelly 1PM Mini Gen4 / Shelly 1PM mini g4 Right master shower / area Master Bathroom | 0 | `switch.shelly1pmminig4_d885acf09018` | Master Bathroom |
| 7 | 17:42:04 | `shelly1pmminig4_d885acf08330_input_0` | Shelly 1PM Mini Gen4 / Shelly 1PM mini g4 left master shower / area Master Bathroom | 0 | `switch.shelly1pmminig4_d885acf08330` | Master Bathroom |
| 7 | 17:42:06 | `shelly1pmminig4_d885acf03eac_input_0` | Shelly 1PM Mini Gen4 / Shelly 1PM mini g4 master bath / area Master Bathroom | 0 | `switch.shelly1pmminig4_d885acf03eac` | Master Bathroom |
| 8 | 17:47:09 | `shellydimmerg4us_acebe6ea8934_input_0` | Shelly Dimmer Gen4 US / Shelly dimmer mini g4 Chinny can lights / area Chinenye Room | 0 | `light.shellydimmerg4us_acebe6ea8934` | Chinenye Room |
| 9 | 17:55:22 | `shelly2pmg4_1020baff6c48_input_0` | Shelly 2PM Gen4 / shelly2pmg4-1020baff6c48 | 0 | `switch.shelly2pmg4_1020baff6c48_output_0` | Chinenye Room |
| 9 | 17:55:22 | `shelly2pmg4_1020baff6c48_input_1` | Shelly 2PM Gen4 / shelly2pmg4-1020baff6c48 | 1 | `switch.shelly2pmg4_1020baff6c48_output_1` | Chinenye Room |
| 9 | 17:55:30 | `shellydimmerg4us_acebe6ea8934_input_0` | Shelly Dimmer Gen4 US / Shelly dimmer mini g4 Chinny can lights / area Chinenye Room | 0 | `light.shellydimmerg4us_acebe6ea8934` | Chinenye Room |
| 10 | 18:03:11 | `shelly2pmg4_ccba97ddce48_input_0` | Shelly 2PM Gen4 / shelly2pmg4-ccba97ddce48 | 0 | `switch.shelly2pmg4_ccba97ddce48_output_0` | - |
| 10 | 18:03:11 | `shelly2pmg4_ccba97ddce48_input_1` | Shelly 2PM Gen4 / shelly2pmg4-ccba97ddce48 | 1 | `switch.shelly2pmg4_ccba97ddce48_output_1` | - |
| 11 | 18:04:25 | `shelly2pmg4_98a316732364_input_0` | Shelly 2PM Gen4 / shelly2pmg4-98a316732364 | 0 | `switch.shelly2pmg4_98a316732364_output_0` | - |
| 12 | 18:07:04 | `shelly1pmminig4_acebe6f1d810_input_0` | Shelly 1PM Mini Gen4 / Shelly 1PM mini g4 Front Hall Way / area Front Hall way | 0 | `switch.shelly1pmminig4_acebe6f1d810` | - |
| 13 | 18:09:18 | `shelly2pmg4_ccba97df87fc_input_0` x2 | Shelly 2PM Gen4 / shelly2pmg4-ccba97df87fc | 0 | `switch.shelly2pmg4_ccba97df87fc_output_0` | Gym |
| 13 | 18:09:19 | `shellydimmerg4us_acebe6e80a70_input_0` | Shelly Dimmer Gen4 US / Shelly dimmer 4 gym can lights / area Gym | 0 | `light.shellydimmerg4us_acebe6e80a70` | Gym |
| 14 | 18:09:43 | `shellydimmerg4us_acebe6e80a70_input_0` | Shelly Dimmer Gen4 US / Shelly dimmer 4 gym can lights / area Gym | 0 | `light.shellydimmerg4us_acebe6e80a70` | Gym |
| 15 | 18:13:51 | `shellydimmerg4us_acebe6ea7a8c_input_0` | Shelly Dimmer Gen4 US / Shelly dimmer mini g4 formal living / area Formal Living Room | 0 | `light.shellydimmerg4us_acebe6ea7a8c` | - |
| 15 | 18:13:51 | `shelly1pmminig4_d885acf08004_input_0` | Shelly 1PM Mini Gen4 / Shelly 1PM mini g4 formal / area Formal Living Room | 0 | `switch.shelly1pmminig4_d885acf08004` | - |
| 16 | 18:17:01 | `shelly2pmg4_1020baff4864_input_1` | Shelly 2PM Gen4 / shelly2pmg4-1020baff4864 | 1 | `switch.shelly2pmg4_1020baff4864_output_1` | Study |
| 16 | 18:17:14 | `shelly2pmg4_1020baff4864_input_1` | Shelly 2PM Gen4 / shelly2pmg4-1020baff4864 | 1 | `switch.shelly2pmg4_1020baff4864_output_1` | Study |
| 17 | 18:18:01 | `shelly1pmminig4_a085e3c418d8_input_0` | Shelly 1PM Mini Gen4 / Shelly 1PM mini g4 powder room light / area Powder room | 0 | `switch.shelly1pmminig4_a085e3c418d8` | - |
| 17 | 18:18:01 | `shelly1pmminig4_a085e3bfbe48_input_0` | Shelly 1PM Mini Gen4 / Shelly 1PM mini g4 powder room fan / area Powder room | 0 | `switch.shelly1pmminig4_a085e3bfbe48` | - |
| 17 | 18:18:06 | `shelly1pmminig4_a085e3c418d8_input_0` | Shelly 1PM Mini Gen4 / Shelly 1PM mini g4 powder room light / area Powder room | 0 | `switch.shelly1pmminig4_a085e3c418d8` | - |
| 18 | 18:21:24 | `shellydimmerg4us_acebe6e80a70_input_0` | Shelly Dimmer Gen4 US / Shelly dimmer 4 gym can lights / area Gym | 0 | `light.shellydimmerg4us_acebe6e80a70` | Gym |
| 19 | 18:22:07 | `shellydimmerg4us_acebe6e80a70_input_0` | Shelly Dimmer Gen4 US / Shelly dimmer 4 gym can lights / area Gym | 0 | `light.shellydimmerg4us_acebe6e80a70` | Gym |
| 19 | 18:22:15 | `shellydimmerg4us_acebe6e99ab0_input_0` | Shelly Dimmer Gen4 US / Shelly dimmer g4 master can lights / area Master Bedroom | 0 | `light.shellydimmerg4us_acebe6e99ab0` | Master Bedroom |
| 20 | 18:22:39 | `shellydimmerg4us_acebe6ea7850_input_0` | Shelly Dimmer Gen4 US / Shelly dimmer 4 laundry can lights / area Laundry | 0 | `light.shellydimmerg4us_acebe6ea7850` | Laundry |
| 20 | 18:22:56 | `shellydimmerg4us_acebe6ea7850_input_0` | Shelly Dimmer Gen4 US / Shelly dimmer 4 laundry can lights / area Laundry | 0 | `light.shellydimmerg4us_acebe6ea7850` | Laundry |
| 21 | 18:24:57 | `shelly2pmg4_ccba97e086b0_input_1` x2 | Shelly 2PM Gen4 / shelly2pmg4-ccba97e086b0 | 1 | `switch.shelly2pmg4_ccba97e086b0_output_1` | Game room |
| 21 | 18:24:58 | `game_room_shelly_dimmer_mini_g4_gameroom_input_0` | Shelly Dimmer Gen4 US / Shelly Dimmer mini g4 gameroom / area Game room | 0 | `light.shellydimmerg4us_acebe6ea8218` | Game room |
| 22 | 18:25:45 | `media_room_shelly_dimmer_mini_g4_media_room_input_0` | Shelly Dimmer Gen4 US / Shelly Dimmer mini g4 media room / area Media Room | 0 | `light.shellydimmerg4us_acebe6ea8518` | Media Room |
| 23 | 18:26:12 | `media_room_shelly_dimmer_mini_g4_media_room_input_0` | Shelly Dimmer Gen4 US / Shelly Dimmer mini g4 media room / area Media Room | 0 | `light.shellydimmerg4us_acebe6ea8518` | Media Room |
| 23 | 18:26:16 | `media_room_shelly_dimmer_mini_g4_media_room_input_0` | Shelly Dimmer Gen4 US / Shelly Dimmer mini g4 media room / area Media Room | 0 | `light.shellydimmerg4us_acebe6ea8518` | Media Room |
| 23 | 18:26:32 | `shellydimmerg4us_acebe6ed5e5c_input_0` | Shelly Dimmer Gen4 US / Shelly dimmer mini g4 Up Guest can / area Up Guest Bedroom | 0 | `light.shellydimmerg4us_acebe6ed5e5c` | Up Guest Bedroom |
| 23 | 18:26:33 | `media_room_shelly_dimmer_mini_g4_media_room_input_0` | Shelly Dimmer Gen4 US / Shelly Dimmer mini g4 media room / area Media Room | 0 | `light.shellydimmerg4us_acebe6ea8518` | Media Room |
| 24 | 18:27:15 | `shellydimmerg4us_acebe6ed5e5c_input_0` | Shelly Dimmer Gen4 US / Shelly dimmer mini g4 Up Guest can / area Up Guest Bedroom | 0 | `light.shellydimmerg4us_acebe6ed5e5c` | Up Guest Bedroom |
| 25 | 18:27:40 | `shelly2pmg4_1020baff6c48_input_0` | Shelly 2PM Gen4 / shelly2pmg4-1020baff6c48 | 0 | `switch.shelly2pmg4_1020baff6c48_output_0` | Chinenye Room |
| 25 | 18:28:00 | `shelly2pmg4_98a316732364_input_0` | Shelly 2PM Gen4 / shelly2pmg4-98a316732364 | 0 | `switch.shelly2pmg4_98a316732364_output_0` | - |
| 25 | 18:28:06 | `shelly2pmg4_98a316732364_input_0` | Shelly 2PM Gen4 / shelly2pmg4-98a316732364 | 0 | `switch.shelly2pmg4_98a316732364_output_0` | - |
| 25 | 18:28:10 | `shelly2pmg4_1020baff6c48_input_0` | Shelly 2PM Gen4 / shelly2pmg4-1020baff6c48 | 0 | `switch.shelly2pmg4_1020baff6c48_output_0` | Chinenye Room |
| 26 | 18:28:41 | `shellydimmerg4us_acebe6ea8bd8_input_0` | Shelly Dimmer Gen4 US / Shelly dimmer mini g4 KC room / area Kelechi room | 0 | `light.shellydimmerg4us_acebe6ea8bd8` | Kelechi room |

### Burst B: 2026-12-19 20:12 to 20:16

| grp | time CST (MM-DD HH:MM:SS) | input entity (x = raw transitions within 3s) | device (model / name / area) | ch | relay driven | URA room(s) referencing relay |
|---|---|---|---|---|---|---|
| 1 | 20:12:05 | `shellydimmerg4us_acebe6e99ab0_input_0` | Shelly Dimmer Gen4 US / Shelly dimmer g4 master can lights / area Master Bedroom | 0 | `light.shellydimmerg4us_acebe6e99ab0` | Master Bedroom |
| 1 | 20:12:06 | `shelly1pmminig4_d885acf07d64_input_0` | Shelly 1PM Mini Gen4 / Shelly 1PM mini g4 master fan / area Master Bedroom | 0 | `switch.shelly1pmminig4_d885acf07d64` | Master Bedroom |
| 1 | 20:12:20 | `shelly1pmminig4_d885acf04518_input_0` | Shelly 1PM Mini Gen4 / Shelly 1PM mini g4 master bath hall / area Master Bathroom | 0 | `switch.shelly1pmminig4_d885acf04518` | Master Bathroom |
| 1 | 20:12:23 | `shelly1pmminig4_d885acf05d58_input_0` | Shelly 1PM Mini Gen4 / Shelly 1PM mini g4 master bath left mirror / area Master Bathroom | 0 | `switch.shelly1pmminig4_d885acf05d58` | Master Bathroom |
| 1 | 20:12:24 | `shelly1pmminig4_d885acf05580_input_0` | Shelly 1PM Mini Gen4 / Shelly 1PM mini g4 master bath fan / area Master Bathroom | 0 | `switch.shelly1pmminig4_d885acf05580` | Master Bathroom |
| 1 | 20:12:27 | `shelly1pmminig4_d885acf09018_input_0` | Shelly 1PM Mini Gen4 / Shelly 1PM mini g4 Right master shower / area Master Bathroom | 0 | `switch.shelly1pmminig4_d885acf09018` | Master Bathroom |
| 1 | 20:12:27 | `shelly1pmminig4_d885acf08330_input_0` | Shelly 1PM Mini Gen4 / Shelly 1PM mini g4 left master shower / area Master Bathroom | 0 | `switch.shelly1pmminig4_d885acf08330` | Master Bathroom |
| 1 | 20:12:33 | `shelly1pmminig4_d885acf02734_input_0` | Shelly 1PM Mini Gen4 / Shelly1PMG4 Japanese Toilet / area Japanese Toilet | 0 | `switch.shelly1pmminig4_d885acf02734` | - |
| 1 | 20:12:34 | `shelly1pmminig4_d885acf0a41c_input_0` | Shelly 1PM Mini Gen4 / Shelly 1PM mini g4 japanese toilet fan / area Master Bathroom | 0 | `switch.shelly1pmminig4_d885acf0a41c` | Master Bathroom |
| 1 | 20:12:38 | `shelly1pmminig4_d885acf0a41c_input_0` | Shelly 1PM Mini Gen4 / Shelly 1PM mini g4 japanese toilet fan / area Master Bathroom | 0 | `switch.shelly1pmminig4_d885acf0a41c` | Master Bathroom |
| 1 | 20:12:49 | `shelly1pmminig4_d885acf0a41c_input_0` x2 | Shelly 1PM Mini Gen4 / Shelly 1PM mini g4 japanese toilet fan / area Master Bathroom | 0 | `switch.shelly1pmminig4_d885acf0a41c` | Master Bathroom |
| 1 | 20:12:50 | `shelly1pmminig4_d885acf02734_input_0` x3 | Shelly 1PM Mini Gen4 / Shelly1PMG4 Japanese Toilet / area Japanese Toilet | 0 | `switch.shelly1pmminig4_d885acf02734` | - |
| 1 | 20:12:53 | `shelly1pmminig4_d885acf0a41c_input_0` | Shelly 1PM Mini Gen4 / Shelly 1PM mini g4 japanese toilet fan / area Master Bathroom | 0 | `switch.shelly1pmminig4_d885acf0a41c` | Master Bathroom |
| 2 | 20:13:29 | `shelly1pmminig4_d885acf05580_input_0` | Shelly 1PM Mini Gen4 / Shelly 1PM mini g4 master bath fan / area Master Bathroom | 0 | `switch.shelly1pmminig4_d885acf05580` | Master Bathroom |
| 2 | 20:13:29 | `shelly1pmminig4_d885acf05d58_input_0` | Shelly 1PM Mini Gen4 / Shelly 1PM mini g4 master bath left mirror / area Master Bathroom | 0 | `switch.shelly1pmminig4_d885acf05d58` | Master Bathroom |
| 3 | 20:15:01 | `shelly1pmminig4_d885acf08330_input_0` | Shelly 1PM Mini Gen4 / Shelly 1PM mini g4 left master shower / area Master Bathroom | 0 | `switch.shelly1pmminig4_d885acf08330` | Master Bathroom |
| 3 | 20:15:02 | `shelly1pmminig4_d885acf09018_input_0` | Shelly 1PM Mini Gen4 / Shelly 1PM mini g4 Right master shower / area Master Bathroom | 0 | `switch.shelly1pmminig4_d885acf09018` | Master Bathroom |
| 3 | 20:15:07 | `shelly1pmminig4_d885acf0cba4_input_0` x2 | Shelly 1PM Mini Gen4 / Shelly 1PM mini g4 Right master mirror / area Master Bathroom | 0 | `switch.shelly1pmminig4_d885acf0cba4` | Master Bathroom |
| 4 | 20:15:46 | `shelly1pmminig4_a085e3c418d8_input_0` | Shelly 1PM Mini Gen4 / Shelly 1PM mini g4 powder room light / area Powder room | 0 | `switch.shelly1pmminig4_a085e3c418d8` | - |
| 4 | 20:15:46 | `shelly1pmminig4_a085e3bfbe48_input_0` | Shelly 1PM Mini Gen4 / Shelly 1PM mini g4 powder room fan / area Powder room | 0 | `switch.shelly1pmminig4_a085e3bfbe48` | - |
| 5 | 20:16:36 | `shelly1pmminig4_a085e3bfbe48_input_0` | Shelly 1PM Mini Gen4 / Shelly 1PM mini g4 powder room fan / area Powder room | 0 | `switch.shelly1pmminig4_a085e3bfbe48` | - |
| 5 | 20:16:36 | `shelly1pmminig4_a085e3c418d8_input_0` | Shelly 1PM Mini Gen4 / Shelly 1PM mini g4 powder room light / area Powder room | 0 | `switch.shelly1pmminig4_a085e3c418d8` | - |
| 6 | 20:17:34 | `shellydimmerg4us_acebe6e81420_input_0` | Shelly Dimmer Gen4 US / Shelly Dimmer mini g4 Scullery Can lights / area Scullery Kitchen | 0 | `light.shellydimmerg4us_acebe6e81420` | - |

## Last press per input that fired in the 72 h window (oldest first)

| input | device name | area | rooms (relay refs) | last press CST | in burst A |
|---|---|---|---|---|---|
| `shelly1pmminig4_a085e3be5068_input_0` | Shelly 1PM mini g4 upstairs balcony | Balcony | - | 12-17 10:31:35 | no |
| `shelly2pmg4_ccba97e086b0_input_0` | shelly2pmg4-ccba97e086b0 | - | - | 12-17 10:40:40 | no |
| `shellydimmerg4us_acebe6e81128_input_0` | Shelly Dimmer g4 dinning room Chandelier | Morning room | - | 12-17 20:40:22 | no |
| `shelly1pmminig4_d885acf0a2b4_input_0` | Shelly 1PM mini g4 fancy closet | Master Closet | - | 12-18 04:39:16 | no |
| `shelly1pmminig4_acebe6e32e28_input_0` | Shelly 1PM mini g4 Mudroom | Mudroom | - | 12-18 17:35:01 | no |
| `shelly2pmg4_ccba97df87f4_input_0` | Shelly 2PM mini g4  Guest BR DS shower light | Downstairs Guest Bathroom | - | 12-18 17:46:48 | no |
| `shelly2pmg4_1020baff4de0_input_0` | shelly2pmg4-1020baff4de0 | - | - | 12-18 17:59:26 | no |
| `shelly2pmg4_1020baff4de0_input_1` | shelly2pmg4-1020baff4de0 | - | - | 12-18 17:59:26 | no |
| `shelly1pmminig4_d885acf05010_input_0` | shelly1pmminig4-d885acf05010 | - | - | 12-18 17:59:26 | no |
| `down_guest_bedroom_shelly_dimmer_mini_g4_downstair_guest_room_input_0` | Shelly Dimmer mini g4 Downstair Guest room | Down Guest Bedroom | Down Guest Bedroom | 12-18 18:18:39 | no |
| `shelly1pmminig4_d885acf0d824_input_0` | Shelly 1PM mini g4 laundry fan | Laundry | Laundry | 12-18 19:17:19 | no |
| `shelly2pmg4_48f6eed83eac_input_0` | shelly2pmg4-48f6eed83eac | - | - | 12-18 21:59:15 | no |
| `shelly1pmminig4_d885acf089ac_input_0` | Shelly 1PM mini g4 scullery hall | Gym Hallway | - | 12-18 22:06:16 | no |
| `shellydimmerg4us_acebe6e81558_input_0` | Shelly Dimmer mini g4 Breakfast | Morning room | - | 12-18 22:11:30 | no |
| `shelly2pmg4_e4b0636ea824_input_1` | shelly2pmg4-e4b0636ea824 | - | Down Guest Bedroom | 12-19 01:40:16 | no |
| `shelly2pmg4_e4b0636ea824_input_0` | shelly2pmg4-e4b0636ea824 | - | - | 12-19 01:40:33 | no |
| `kitchen_shelly_dimmer_mini_g4_main_kitchen_led_input_0` | Shelly dimmer mini g4 main kitchen Led | Kitchen | Kitchen | 12-19 02:53:50 | no |
| `shelly2pmg4_98a3166d5bc8_input_1` | shelly2pmg4-98a3166d5bc8 | - | - | 12-19 04:13:19 | no |
| `shelly1pmminig4_d885acf055a8_input_0` | Shelly 1PM mini g4 master unsure | Master Bedroom | Master Bedroom | 12-19 09:36:55 | no |
| `shelly1pmminig4_d885acf0513c_input_0` | Shelly 1PM mini g4 Garage1 | Garage | - | 12-19 11:23:44 | no |
| `kitchen_shelly_dimmer_mini_g4_main_kitchen_can_lights_input_0` | Shelly dimmer mini g4 main kitchen can lights | Kitchen | Kitchen | 12-19 17:13:54 | yes |
| `shelly1pmminig4_d885acf0a1f8_input_0` | Shelly 1PM mini g4 Main Kitchen | Kitchen | Kitchen | 12-19 17:13:55 | yes |
| `shelly1pmminig4_d885acf03eac_input_0` | Shelly 1PM mini g4 master bath | Master Bathroom | Master Bathroom | 12-19 17:42:06 | yes |
| `shelly2pmg4_1020baff6c48_input_1` | shelly2pmg4-1020baff6c48 | - | Chinenye Room | 12-19 17:55:22 | yes |
| `shellydimmerg4us_acebe6ea8934_input_0` | Shelly dimmer mini g4 Chinny can lights | Chinenye Room | Chinenye Room | 12-19 17:55:30 | yes |
| `shelly2pmg4_ccba97ddce48_input_0` | shelly2pmg4-ccba97ddce48 | - | - | 12-19 18:03:11 | yes |
| `shelly2pmg4_ccba97ddce48_input_1` | shelly2pmg4-ccba97ddce48 | - | - | 12-19 18:03:11 | yes |
| `shelly2pmg4_ccba97df87fc_input_0` | shelly2pmg4-ccba97df87fc | - | Gym | 12-19 18:09:18 | yes |
| `shelly2pmg4_1020baff4864_input_1` | shelly2pmg4-1020baff4864 | - | Study | 12-19 18:17:14 | yes |
| `shellydimmerg4us_acebe6e80a70_input_0` | Shelly dimmer 4 gym can lights | Gym | Gym | 12-19 18:22:07 | yes |
| `shellydimmerg4us_acebe6ea7850_input_0` | Shelly dimmer 4 laundry can lights | Laundry | Laundry | 12-19 18:22:56 | yes |
| `shelly2pmg4_ccba97e086b0_input_1` | shelly2pmg4-ccba97e086b0 | - | Game room | 12-19 18:24:57 | yes |
| `game_room_shelly_dimmer_mini_g4_gameroom_input_0` | Shelly Dimmer mini g4 gameroom | Game room | Game room | 12-19 18:24:58 | yes |
| `media_room_shelly_dimmer_mini_g4_media_room_input_0` | Shelly Dimmer mini g4 media room | Media Room | Media Room | 12-19 18:26:33 | yes |
| `shellydimmerg4us_acebe6ed5e5c_input_0` | Shelly dimmer mini g4 Up Guest can | Up Guest Bedroom | Up Guest Bedroom | 12-19 18:27:15 | yes |
| `shelly2pmg4_98a316732364_input_0` | shelly2pmg4-98a316732364 | - | - | 12-19 18:28:06 | yes |
| `shellydimmerg4us_acebe6ea8bd8_input_0` | Shelly dimmer mini g4 KC room | Kelechi room | Kelechi room | 12-19 18:28:41 | yes |
| `shellydimmerg4us_acebe6e99ab0_input_0` | Shelly dimmer g4 master can lights | Master Bedroom | Master Bedroom | 12-19 20:12:05 | yes |
| `shelly1pmminig4_d885acf07d64_input_0` | Shelly 1PM mini g4 master fan | Master Bedroom | Master Bedroom | 12-19 20:12:06 | no |
| `shelly1pmminig4_d885acf05580_input_0` | Shelly 1PM mini g4 master bath fan | Master Bathroom | Master Bathroom | 12-19 20:13:29 | no |
| `shelly1pmminig4_d885acf05d58_input_0` | Shelly 1PM mini g4 master bath left mirror | Master Bathroom | Master Bathroom | 12-19 20:13:29 | no |
| `shelly1pmminig4_d885acf08330_input_0` | Shelly 1PM mini g4 left master shower | Master Bathroom | Master Bathroom | 12-19 20:15:01 | yes |
| `shelly1pmminig4_d885acf09018_input_0` | Shelly 1PM mini g4 Right master shower | Master Bathroom | Master Bathroom | 12-19 20:15:02 | yes |
| `shelly1pmminig4_d885acf0cba4_input_0` | Shelly 1PM mini g4 Right master mirror | Master Bathroom | Master Bathroom | 12-19 20:15:07 | no |
| `shelly1pmminig4_a085e3bfbe48_input_0` | Shelly 1PM mini g4 powder room fan | Powder room | - | 12-19 20:16:36 | yes |
| `shellydimmerg4us_acebe6e81420_input_0` | Shelly Dimmer mini g4 Scullery Can lights | Scullery Kitchen | - | 12-19 20:17:34 | no |
| `shelly1pmminig4_a085e3c418d8_input_0` | Shelly 1PM mini g4 powder room light | Powder room | - | 12-19 20:37:25 | yes |
| `shellydimmerg4us_acebe6ea7a8c_input_0` | Shelly dimmer mini g4 formal living | Formal Living Room | - | 12-19 20:44:27 | yes |
| `shelly1pmminig4_d885acf08004_input_0` | Shelly 1PM mini g4 formal | Formal Living Room | - | 12-19 20:44:28 | yes |
| `shelly1pmminig4_acebe6f1d810_input_0` | Shelly 1PM mini g4 Front Hall Way | Front Hall way | - | 12-19 20:44:33 | yes |
| `shelly2pmg4_98a31674243c_input_0` | shelly2pmg4-98a31674243c | - | - | 12-19 20:48:22 | no |
| `shelly2pmg4_98a3166d5bc8_input_0` | shelly2pmg4-98a3166d5bc8 | - | - | 12-19 20:51:06 | no |
| `living_room_shelly_1pm_mini_g4_living_room_can_lights_input` | Shelly 1PM mini g4 living room Can lights | Living Room | Living Room | 12-19 20:53:06 | no |
| `shelly1pmminig4_d885acf02734_input_0` | Shelly1PMG4 Japanese Toilet | Japanese Toilet | - | 12-19 20:56:21 | no |
| `shelly1pmminig4_d885acf0a41c_input_0` | Shelly 1PM mini g4 japanese toilet fan | Master Bathroom | Master Bathroom | 12-19 20:56:22 | no |
| `shelly1pmminig4_d885acf04518_input_0` | Shelly 1PM mini g4 master bath hall | Master Bathroom | Master Bathroom | 12-19 20:56:36 | no |
| `shelly2pmg4_1020baff6c48_input_0` | shelly2pmg4-1020baff6c48 | - | Chinenye Room | 12-19 21:47:20 | yes |
| `shelly1pmminig4_d885acf08058_input_0` | Shelly 1 PM mini g4 Mirror light | Downstairs Guest Bathroom | - | 12-20 01:23:43 | no |
| `shelly2pmg4_ccba97e0d70c_input_1` | shelly2pmg4-ccba97e0d70c | - | Grandma Room | 12-20 05:53:32 | no |

## Inputs that never fired in the 72 h window (57)

| input | device name | area | rooms (relay refs) |
|---|---|---|---|
| `shelly1pmminig4_acebe6e324f8_input_0` | Shelly 1PM mini g4 gym porch light | Patio | - |
| `shelly1pmminig4_acebe6e766f0_input_0` | Shelly 1 PM mini g4  laundry hall | Down Guest bedroom hallway | Down Guest bedroom hallway |
| `shelly1pmminig4_acebe6e77520_input_0` | Shelly 1PM mini g4 formal dinning can lights | Formal Dining | Formal Dining |
| `shelly1pmminig4_acebe6f0babc_input_0` | Shelly 1PM mini g4 upstairs hall stairs | Upstairs Landing | - |
| `shelly1pmminig4_d885acf05f14_input_0` | Shelly 1PM mini g4 upstairs study nook | Upstairs nook | - |
| `shelly1pmminig4_d885acf08a88_input_0` | Shelly 1PM mini g4 Wine room | Wine Room | - |
| `shelly1pmminig4_d885acf055f4_input_0` | Shelly 1PM mini g4 Stairs Chandelier | - | - |
| `shelly1pmminig4_d885acf076d0_input_0` | Shelly 1PM mini g4 gameroom sink | Game room | Game room |
| `shelly1pmminig4_d885acf0528c_input_0` | Shelly 1PM mini g4  garage | Garage | - |
| `shelly1pmminig4_d885acf08054_input_0` | Shelly 1PM mini g4 upstairs Hall | Upstairs Landing | - |
| `shelly1pmminig4_d885acf09980_input_0` | Shelly 1PM mini g4 Guest downstairs closet | Down Guest bedroom closet | - |
| `shelly1pmminig4_a085e3bfbf44_input_0` | Shelly 1PM mini g4 master bedroom hallway | - | - |
| `shellydimmerg4us_acebe6ed5e5c_input_1` | Shelly dimmer mini g4 Up Guest can | Up Guest Bedroom | - |
| `shellydimmerg4us_acebe6e80598_input_1` | Shelly dimmer mini g4 Grandma can lights | Grandma Room | - |
| `shellydimmerg4us_acebe6ed63e0_input_1` | Shelly dimmer mini g4 main kitchen can lights | Kitchen | - |
| `shellydimmerg4us_acebe6ea8934_input_1` | Shelly dimmer mini g4 Chinny can lights | Chinenye Room | - |
| `shellydimmerg4us_acebe6ea8218_input_1` | Shelly Dimmer mini g4 gameroom | Game room | - |
| `shellydimmerg4us_acebe6ea8188_input_1` | Shelly dimmer mini g4 main kitchen Led | Kitchen | - |
| `shellydimmerg4us_acebe6ea7850_input_1` | Shelly dimmer 4 laundry can lights | Laundry | - |
| `shellydimmerg4us_acebe6ea7a8c_input_1` | Shelly dimmer mini g4 formal living | Formal Living Room | - |
| `shellydimmerg4us_acebe6e81558_input_1` | Shelly Dimmer mini g4 Breakfast | Morning room | - |
| `shellydimmerg4us_acebe6e81420_input_1` | Shelly Dimmer mini g4 Scullery Can lights | Scullery Kitchen | - |
| `shellydimmerg4us_acebe6e80a70_input_1` | Shelly dimmer 4 gym can lights | Gym | - |
| `shellydimmerg4us_acebe6e80a34_input_1` | Shelly Dimmer mini g4 Downstair Guest room | Down Guest Bedroom | - |
| `shellydimmerg4us_acebe6e9c774_input_0` | Shelly dimmer mini g4 scullery LED | - | - |
| `shellydimmerg4us_acebe6e9c774_input_1` | Shelly dimmer mini g4 scullery LED | - | - |
| `shelly2pmg4_1020bafd2358_input_0` | Shelly 2PM mini g4 up Guest who knows | Up Guest Bedroom | Up Guest Bedroom |
| `shelly2pmg4_1020bafd2358_input_1` | Shelly 2PM mini g4 up Guest who knows | Up Guest Bedroom | - |
| `shelly2pmg4_98a3166e8730_input_0` | shelly2pmg4-98a3166e8730 | - | Kelechi room |
| `shelly2pmg4_98a3166e8730_input_1` | shelly2pmg4-98a3166e8730 | - | - |
| `shelly2pmg4_ccba97df87fc_input_1` | shelly2pmg4-ccba97df87fc | - | Gym |
| `shelly2pmg4_ccba97df87f4_input_1` | Shelly 2PM mini g4  Guest BR DS shower light | Downstairs Guest Bathroom | - |
| `shelly2pmg4_ccba97dc501c_input_0` | shelly2pmg4-ccba97dc501c | - | - |
| `shelly2pmg4_ccba97dc501c_input_1` | shelly2pmg4-ccba97dc501c | - | - |
| `shelly2pmg4_1020baff4864_input_0` | shelly2pmg4-1020baff4864 | - | Study |
| `shelly2pmg4_1020baff8b30_input_0` | shelly2pmg4-1020baff8b30 | - | Chinenye Room |
| `shelly2pmg4_1020baff8b30_input_1` | shelly2pmg4-1020baff8b30 | - | Chinenye Room |
| `shelly2pmg4_98a316732364_input_1` | shelly2pmg4-98a316732364 | - | - |
| `shelly2pmg4_98a31674243c_input_1` | shelly2pmg4-98a31674243c | - | - |
| `shelly1pmminig4_d885acf03178_input_0` | Shelly 1PM mini g4 KC bathroom fan | Kelechi Bathroom | - |
| `shelly1pmminig4_d885acf0a75c_input_0` | Shelly 1PM mini g4 KC closet | - | - |
| `shelly1pmminig4_d885acf08bd8_input_0` | Shelly 1PM mini g4 non fancy toilet | Master Bath Toilet 1 | - |
| `shelly1pmminig4_d885acf06358_input_0` | Shelly 1PM mini g4 non fancy toilet | Master Bath Toilet 1 | - |
| `shelly2pmg4_ccba97e0d70c_input_0` | shelly2pmg4-ccba97e0d70c | - | Grandma Room |
| `shellydimmerg4us_acebe6e99ab0_input_1` | Shelly dimmer g4 master can lights | Master Bedroom | - |
| `shellydimmerg4us_acebe6ea8518_input_1` | Shelly Dimmer mini g4 media room | Media Room | - |
| `shellydimmerg4us_acebe6ea8bd8_input_1` | Shelly dimmer mini g4 KC room | Kelechi room | - |
| `grandma_room_shelly_dimmer_mini_g4_grandma_can_lights_input_0` | Shelly dimmer mini g4 Grandma can lights | Grandma Room | Grandma Room |
| `living_room_shelly_1pm_mini_g4_livingroom_chandelier_input` | Shelly 1PM mini g4 livingroom chandelier | Living Room | Living Room |
| `morning_room_shelly_dimmer_g4_dinning_room_chandelier_input_1` | Shelly Dimmer g4 dinning room Chandelier | Morning room | - |
| `shellydimmerg4us_e8f60a78f73c_input_0` | shellydimmerg4us-e8f60a78f73c | - | - |
| `shellydimmerg4us_e8f60a78f73c_input_1` | shellydimmerg4us-e8f60a78f73c | - | - |
| `shellydimmerg4us_e8f60a7a042c_input_0` | shellydimmerg4us-e8f60a7a042c | - | - |
| `shellydimmerg4us_e8f60a7a042c_input_1` | shellydimmerg4us-e8f60a7a042c | - | - |
| `shellydimmerg4us_acebe6e93640_input_0` | shellydimmerg4us-acebe6e93640 | - | - |
| `shellydimmerg4us_acebe6e93640_input_1` | shellydimmerg4us-acebe6e93640 | - | - |
| `shelly2pmg4_48f6eed83eac_input_1` | shelly2pmg4-48f6eed83eac | - | - |
