# Reference: first-line titles URA's Notification Manager can send on iMessage / WhatsApp

Prepared 2026-12-27 18:11 CST by read-only probe. Audience: an external consumer (Tendril) that must tell URA alerts apart from human-written messages. No message bodies, names, phone numbers or addresses are recorded here; placeholders are in angle brackets.

## 1. Wire format (verified in source)

| Channel | First line | Rest | Source |
|---|---|---|---|
| iMessage (BlueBubbles `send_message`) | `<title>` | `\n<message>` | `custom_components/universal_room_automation/domain_coordinators/notification_manager.py` `_send_imessage` line 4280: `outbound_text = f"{title}\n{message}"` |
| WhatsApp (wa_bridge / whatsapp `send_message`) | `*<title>*` (asterisks, i.e. bold) | `\n<message>` | same file, `_send_whatsapp` line 3856: `outbound_text = f"*{title}*\n{message}"` |

- An image or snapshot is added to the payload as `attachment` / `media_path` / `media_url` (lines 3857-3862, 4281-4287). The text above is always sent with it. There is no image-only send.
- Nothing prefixes or suffixes the title in the send helpers. The title is exactly what the caller passed.
- Titles contain an em dash (U+2014) in several families (`Perimeter Alert — ...`, `URA Optimizer — ...`). Match on the exact character, not a hyphen.
- CRITICAL alerts append a response-instruction footer to the BODY (`message_with_dict`, lines 2836-2841). It does not change the title.

## 2. Answers to the specific questions

1. **Repeats do not change the title.**
   - Slot repeat rounds send `data["title"]` unchanged (lines 7036-7065, WhatsApp and iMessage legs).
   - The post-cooldown re-fire calls `async_notify(title=data["title"])` (line 7609-7612).
   - The only title edits anywhere in NM are the three audit-row prefixes `[ACK]`, `[CLEARED]`, `[STALE]` (lines 7378, 5327, 11021, 11111). Those are DB rows, not sends (see section 6).
   - There is no "Reminder", "Still" or "Repeat" title prefix. `Still unacknowledged:` and `Still repeating:` exist only as BODY text.
2. **Life-safety combined rounds do not build a new title.**
   - `_ls_round_send_combined` (line 5738) uses the headline alarm's own title: `title = head["title"]` (line 5850). The headline is the slot alarm if routed to the person, otherwise the first due routed alarm.
   - Other live alarms are appended to the BODY as `Also unacked: <HAZARD>, <LOCATION> (<age>); ...` (`_ls_also_line`, line 4837). There is no count in the title.
   - Any all-clear lines for that person are appended to the end of the BODY (lines 5858-5864), under the alarm's title.
   - Consequence: a message titled with a live alarm's title can contain `All clear: ...` body lines.
3. **"All clear" IS a title, not only a body line.**
   - Standalone all-clear sends use title `All clear` through `_ls_send_text` (line 5676), called at lines 5734, 5843, 5965 and 6703.
   - Body is one or more lines `All clear: <LABEL> (cleared HH:MM, no ack needed)` (line 5665-5668), optionally followed by `\nStill repeating: <LABEL>; <LABEL>` (line 5731-5732).
   - Wire first line: iMessage `All clear`, WhatsApp `*All clear*`.
   - `_ls_send_text` sends directly to the channel helpers and does not call `database.log_notification`, so these sends leave no `notification_log` row.
4. **Daily and held summary.**
   - Title is `URA Daily Summary` (lines 10670-10719).
   - The body's FIRST line is usually also `URA Daily Summary (<Month DD, YYYY>)` (lines 10444, 10457, 10800, 10838), so the visible text repeats.
   - When a life-safety alarm is outstanding, the body starts with `Still unacknowledged: <LABEL> (since <Day HH:MM>); ... Acknowledge from the alarm notification on your phone, or reply with your safe word.` (built around line 10530). That line sits above the date line.

## 3. Method and limits

- Enumerated senders: every call to `_send_imessage` / `_send_whatsapp` in `notification_manager.py` (lines 3123, 3162, 5706, 5713, 5896, 5907, 7054, 7064, 8961, 8968, 10004, 10010, 10684-10719, 11356-11361).
- Enumerated callers: AST scans of the whole `custom_components/universal_room_automation` tree for `async_notify` calls (about 47 sites), for wrappers whose `title` parameter flows into `async_notify` (`_send_nm_alert` in energy and hvac_override, `_s10_notify`, `_fast_path_nm`, `_nm_carrier_reload_note`, `_ls_fire_anomaly`, `_notify` in security_garage_auto, `_fire_mute_tripwire`, `fire_stuck_signal*`, `_calibrator_notify`, `_maybe_fire_nm`), and for every `NotificationAction(description=...)`, because `manager.py:1170` sends `title=action.description`.
- Each wrapper's callers were then scanned for the literal passed as `title`. Where a title is built from a variable that I did not trace to every literal, the row says "not fully traced".
- The title lists are exhaustive for the call patterns above. A caller using a pattern I did not scan could be missing. The DB cross-check in section 5 found no title absent from this list.

### Routing on this install (read 2026-12-27 from the HA `.storage/core.config_entries`, Coordinator Manager entry)

| Key | Live value | Default (const.py) |
|---|---|---|
| `nm_imessage_enabled` / `nm_imessage_severity` | True / **CRITICAL** | HIGH (const.py:5227) |
| `nm_whatsapp_enabled` / `nm_whatsapp_severity` | True / **CRITICAL** | HIGH (const.py:5226) |
| `nm_companion_severity` | HIGH | HIGH |
| `nm_pushover_severity` | CRITICAL | MEDIUM |

- Person records on this install carry no stored routing-matrix or hazard-override keys (key names only inspected). `_route_for_recipient` then falls back to `_channel_qualifies`, which is `severity >= threshold` (notification_manager.py:10240-10270). A derived (materialized) matrix could differ; I did not read it, so treat the matrix as unknown.
- Consequence on this install: a normal `async_notify` send reaches iMessage or WhatsApp only when its severity is **CRITICAL**. A HIGH, MEDIUM or LOW title appears on those channels only via:
  - (a) the digest or held summary, when the recipient's delivery preference or digest channels select them (the title is then `URA Daily Summary`, not the alert's own);
  - (b) the life-safety floor fallback `_ls_floor_fallback_send` (line 10020), which sends outside the severity gate;
  - (c) a different install with the default HIGH thresholds.
- In the "Reach" column below: **Yes** means the code literal severity is CRITICAL or the title is produced by a path that bypasses the threshold. **No (sev)** means the code literal severity is below CRITICAL, so it would not reach these channels on this install. **May** means severity is variable or the title was not fully traced.

## 4. Title table

Severity shown is the code literal at the call site. "DB" is the count of `notification_log` rows (title not starting `[`) whose `channel` contains `imessage` or `whatsapp`, over the available history (see section 5; the table only starts 2026-11-27, so 180 d = all of it). A dash means 0 rows. Row counts are per logged send batch, not per recipient.

### 4.1 Titles built inside Notification Manager

| Title template | Source file:function (line) | Reach iMessage / WhatsApp? | DB (180 d) |
|---|---|---|---|
| `All clear` | notification_manager.py `_ls_send_text` (5676) via `_ls_send_all_clear_separate` (5734), combined round (5965), gentle quiet round (6703), 5843 | Yes (sent only on channels the person was paged on; WhatsApp life_safety exempt from rate cap) | - (not logged) |
| `<ORIGINAL ALARM TITLE>` carrying an extra body line `Also unacked: ...` and/or `All clear: ...` lines (not a new title) | `_ls_round_send_combined` (5738-5930) | Yes (CRITICAL life-safety rounds) | counted under the original title |
| `<ORIGINAL ALARM TITLE>` (repeat of the same alert) | repeat loop (7036-7065), post-cooldown re-fire (7609) | Yes (repeats are Severity.CRITICAL) | counted under the original title |
| `<ORIGINAL ALARM TITLE>` via floor fallback | `_send_on_channel` (10009-10014) via `_ls_floor_fallback_send` (10020-10045) | Yes (outside the severity gate; first enabled channel with a handle) | not separately logged (unknown) |
| `URA` (reply / menu / status text) | `_send_reply` (8961, 8968) | Yes (whichever channel the inbound arrived on) | - (not in notification_log; inbound log is separate) |
| `URA Daily Summary` | `_deliver_digest` (10670-10719), callers 10474, 10554, 10562 | Yes, if the recipient's digest channels or fallback chain reach iMessage/WhatsApp | - |
| `URA Test Notification` | `async_test_notification` (11334; sends at 11356, 11361 when `channel` is given) | Yes when `channel` is `whatsapp` or `imessage`. Without a channel it goes through `async_notify` at the chosen severity (default MEDIUM) | - |
| `URA test notification` (lower-case t, n) | button.py (678), `coordinator_id="nm_test"`, Severity.HIGH | No (HIGH) on this install | - |
| `Perimeter alerts silenced` | notification_manager.py (8745), LOW | No (LOW) | - |
| `Perimeter alerts resumed` | notification_manager.py (8770), LOW | No (LOW) | - |
| `Weekly Routine Digest` | notification_manager.py (12541), LOW | No (LOW) | - |
| `Routine Pattern Shift` | notification_manager.py (12433), LOW | No (LOW) | - |
| `URA alerts reaching nobody` | notification_manager.py (3501), HIGH | No (HIGH) | - |
| `Life-safety alarm not repeating` | `_ls_fire_anomaly` caller (5454), HIGH | No (HIGH) | - |
| `Life-safety alarm cannot verify its clear` | (5352), HIGH | No (HIGH) | - |
| `Life-safety repeat progress unreadable` | (6512), HIGH | No (HIGH) | - |
| `Unacknowledged alarm missing from summaries` | (6680), HIGH | No (HIGH) | - |
| `Life-safety alarm list unreadable` | (5547), HIGH | No (HIGH) | - |
| `Life-safety alarm reaches nobody` | (6986), HIGH | No (HIGH) | - |
| `WhatsApp alerts sending from the default line` | `fire_stuck_signal` (4139), HIGH | No (HIGH) | - |
| `Notification channel dead: <CHANNEL>` | `fire_stuck_signal` (12253), HIGH | No (HIGH) | - |
| `Stuck signal: <KIND>` for the NM held-alert kind | (9925), HIGH, kind constant `NM_HELD_STUCK_KIND` (value not read) | No (HIGH) | - |

### 4.2 Perimeter (perimeter_alert.py, button.py)

| Title template | Source file:function (line) | Reach? | DB (180 d) |
|---|---|---|---|
| `Perimeter Alert — Person Detected` | perimeter_alert.py dispatch (1923, send 2141); legacy notify-service text (4868) | Yes (severity set from house-state map; logged CRITICAL on every iMessage/WhatsApp row) | 1277 (773 on all four channels, 252 whatsapp only, 233 imessage only, 19 companion+whatsapp) |
| `Perimeter Alert — Person Escalated` | `PERIMETER_EXEMPTION_TITLE` (221), set at 1932 for exemption or break-through | Yes (same path) | 163 (99 all four, 32 imessage, 32 whatsapp) |
| `Perimeter Alert — Vehicle (deep-night)` | (3893, send 3983); also 4865 | May (rows seen are HIGH, so not on this install) | 0 on these channels (9 rows total, companion/digest/none) |
| `Perimeter Alert — Identified` | `FOLLOWUP_TITLE` (6563), sent at 6696 with `quiet=True`, severity copied from the original alert | May (copies the alert's severity, so CRITICAL possible) | 0 (never seen in DB) |
| `Perimeter Alert — TEST (Person)` | button.py (2718), MEDIUM | No (MEDIUM) | 0 (2 rows, digest/none) |
| `Perimeter alert storm` | perimeter_alert.py (3307), MEDIUM | No (MEDIUM) | 0 |
| `Perimeter egress mute is silencing most edges` / `Perimeter egress mute never ran` | `_fire_mute_tripwire` callers (6130, 6152), MEDIUM | No (MEDIUM) | 0 |

### 4.3 Energy (energy.py, energy_write_verify.py, energy_dtg.py, energy_rte_measure.py, energy_circuits)

`_send_nm_alert` (energy.py:12087) maps severity strings to `Severity`; `_maybe_fire_nm` (energy_write_verify.py:2356) defaults to `"critical"` when the caller passes none.

| Title template | Source file:function (line) | Reach? | DB (180 d) |
|---|---|---|---|
| `Envoy write not applied: <SURFACE>` (SURFACE seen: `charge_from_grid`, `reserve_soc`) | energy_write_verify.py (1527), "high" | Reached while logged CRITICAL (to 12-22). Logged HIGH since 12-23, so No on this install now | 78 (charge_from_grid 64, reserve_soc 14) |
| `Envoy write reverted: <SURFACE>` | (1836), "high" | same | 14 |
| `Envoy write self-heal loop: <SURFACE>` | (1339), severity unset, so default critical | Yes | 5 |
| `Envoy write still not applied: <SURFACE>` | (1867/1877), critical | Yes | 0 |
| `Cloud write leg unavailable: <SURFACE>` | (1227), high | No (high) | 0 |
| `Battery reserve not following URA` | (4221), high | No (high) | 0 |
| `Battery below floor while discharging: <SURFACE>` | (4615), severity unset, so critical | Yes | 0 |
| `Pending write stuck (attempt <N>/<MAX>): <SURFACE>` | (4807), high until the last attempt, then critical | May | 0 |
| `URA STAND-DOWN: <SURFACE> non-compliant` | (4859), severity unset, so critical | Yes | 0 |
| `Battery command failed: <SURFACE>` | (2210), high | No (high) | 0 |
| `Battery command churn: <SURFACE>` | (2263), high | No (high) | 0 |
| `EV charger flip-flop: <CHARGER_ID>` | (2337), high | No (high) | 0 |
| `<LABEL> not applied`, `<LABEL> rolled back`, `<LABEL> applied late`, `<LABEL> still not applied`, `<LABEL> write resolved`, each optionally suffixed ` (now costly)`; LABEL is `Charge from grid` or `Battery reserve` | `_episode_page_kwargs` (energy_write_verify.py ~3420-3500); severity "critical" if escalated else first-page ("high" or "critical"); "close" and "summary" pages are quiet or summary-only | May | 0 |
| `Generator Running` | energy.py (12047), severity from alert or `_grade_generator_run()` | May (logged CRITICAL to 12-16) | 38 |
| `Envoy Offline` | energy.py (3924), high | No (high) | 0 |
| `Circuit Anomaly: <CIRCUIT>` | energy.py (8454/8476), medium | No (medium) | 0 |
| `Tripped Breaker: <CIRCUIT>` | energy.py (8450), high; NM page off by default (`CONF_TRIPPED_BREAKER_ROUTE_NM`) | No | 0 |
| `EVSE Paused for Battery Fill` | (14302), low | No (low) | 0 |
| `EVSE Power Sensor Unavailable: <EVSE_ID>` | (8301), high | No (high) | 0 |
| `Car charging start held` | (7282), medium | No | 0 |
| `Enphase Storm Guard is on` | (11373), medium | No | 0 |
| `Battery grid charging for storm` | (11596), low | No | 0 |
| `Overnight grid fill not sized` / `Overnight grid fill fell short` | (11485) / (11523), low | No | 0 |
| `Load shedding on battery export days` | (13828), low | No | 0 |
| `Summer peak export has not run in <N> days` | (13703), medium | No | 0 |
| `EV Force-Charge Override Active` | button.py (2084) via `_send_nm_alert` | not traced (severity not read) | 0 |
| `Battery export schedule not responding` | energy_dtg.py (308), "high" when turning OFF else "low" | No | 0 |
| `Battery export schedule armed outside URA` | energy_dtg.py (336), medium | No | 0 |
| `Battery export schedule armed outside peak` | energy_dtg.py (418), high | No | 0 |
| `Battery round-trip efficiency differs from the setting` | energy_rte_measure.py (293), "low" | No | 0 |

### 4.4 Optimizer

| Title template | Source file:function (line) | Reach? | DB (180 d) |
|---|---|---|---|
| `URA Optimizer — <DIMENSION>` (DIMENSION seen: `comfort`, `sensor_health`; others not enumerated) | optimization.py (6081), critical or high (only those two are sent, line 5972) | May: logged CRITICAL reaches the channels; HIGH does not on this install | 17 (comfort 14, sensor_health 3) |
| `URA Optimizer — write-volume tripwire` | optimization.py (5385), CRITICAL | Yes | 0 |

### 4.5 HVAC

All use `nm.async_notify` with the stated severity. None are CRITICAL except where noted.

| Title template | Source (line) | Reach? | DB |
|---|---|---|---|
| `HVAC Override: <ZONE>` | hvac_override.py (4460, 4544) via its `_send_nm_alert` (8256), default "high" | No (high) unless "critical" is passed | 0 |
| `AC Reset: <ZONE>` / `HVAC Startup Audit: <ZONE>` | hvac_override.py (5355) / (2771) | not traced | 0 |
| `AC Reset FAILED: <ZONE>` | hvac_override.py (5478/5485), "critical" | Yes | 0 |
| `<ZONE> HVAC paused` / `<ZONE> HVAC resumed` | hvac_egress.py (963), LOW | No | 0 |
| `Fast room response paused for <ZONE>` | hvac.py (6140 via `_fast_path_nm`), MEDIUM | No | 0 |
| `Early return alert: <ZONE>` | hvac.py (6444) | not traced | 0 |
| `HVAC S1 reclaim rate high: <ZONE>` | hvac.py (2182), MEDIUM | No | 0 |
| `HVAC room degraded` | hvac.py (5555), MEDIUM | No | 0 |
| `Temp Arrester Override ended (auto)` / `expiring soon` / `ending soon (context changed)` | hvac.py (5593, 5622, 5653), LOW | No | 0 |
| `Temp Arrester Override restored / expired / released across restart` | hvac.py (2262), LOW | No | 0 |
| `Carrier stale - reload issued` (LOW), `Carrier reload ineffective` (HIGH), `Carrier climate stale (age-only)`, `Carrier reload skipped - ambiguous entry` | hvac.py (10405 via `_nm_carrier_reload_note`) | No | 0 |
| `Custom Preset Ranges default is off after restart`, `Original range not restored: <NAME>`, `Thermostat comfort setting differs from the zone's numbers`, `Thermostat is not holding URA's setting`, `HVAC: Custom Preset Ranges held: <ZONE>`, `Thermostat not responding: <NAME>`, `Preset range not taking: <NAME>`, `Putting original ranges back`, `Custom Preset Ranges switch did not resolve` | hvac.py `_s10_notify` (4652; callers 4509, 5206, 5215, 5226, 5275, 5288, 5309, 8187, 8255); severity passed per call, not individually read | May (not traced per call) | 0 |
| `<NAME> <HEALTH CHECK NAME>`, `HVAC data offline` (and the `No data from the ... system` text is BODY) | hvac_health.py `plan_notifications` (~1040-1115) via `_health_notify` (hvac.py 8639), HIGH | No (HIGH) | 0 |
| `HVAC zone <ZONE> stuck` | hvac.py (3301) via stuck-signal, severity default MEDIUM | No | 0 |
| `Governed borrow restore failed: <ZONE_ID> (<KIND>)` | hvac_excursion.py (485), default MEDIUM | No | 0 |

### 4.6 Security and presence

| Title template | Source (line) | Reach? | DB |
|---|---|---|---|
| `Safety alert: <HAZARD MESSAGE>` (examples with values stripped: `Low humidity: <N>% in <ROOM>`, `High CO2 (<N> ppm) in <ROOM>`, `High TVOC (<N> ppb) in <ROOM>`, `Freeze risk: <N>F in <ROOM>`, `Water leak detected in <ROOM>!`) | safety.py `_hazard_notification_action` (2884-2891) -> manager.py (1170) `title=action.description` | May (hazard severity varies, up to CRITICAL for life-safety hazards) | 0 on these channels (seen on companion and digest only) |
| `TEST safety alert: <HAZARD MESSAGE>` | safety.py (`test_safety_hazard`, title_prefix) | May | 0 |
| `Lock not verified` / `Locks offline together` / `Lock freshness signal disabled` / `Lock reporting again` | security_lock_freshness.py (51-54, 348, 408, 427, 528), HIGH, MEDIUM for the clear notice | No (HIGH) on this install | 0 |
| `<NAME> arrived` / `<NAME> left` / `<NAME> came in` (NAME is a person's display name or `Someone`) | transit_validator.py (3488; verbs 3379-3391), LOW | No (LOW) | 0 |
| `Garage lockout unreadable after <NAME> got home` / `Garage may be locked after <NAME> got home` / `<NAME> may be locked out of the garage` / `Garage still locked after <NAME> got home` | security_lock_regime.py (1628-1666), HIGH | No (HIGH) | 0 |
| `Garage lockout released without a resident arrival`, `Away Lock release failed`, `Garage lockout release failed` (HIGH); `Away Lock` (LOW) | security_lock_regime.py (2133, 2343, 2373, 2895) | No | 0 |
| `Closing <DOOR>`, `<DOOR> still open after the <WHEN> close`, `<DOOR> open <N> min`, `Arriving?`, `Garage auto-open setup`, `Garage car signal is silent`, `Closed <DOOR>: nobody came in`, `<DOOR> open: no entry seen`, `Garage car check keeps disagreeing` | security_garage_auto.py (`_notify` 1233; callers 1188, 1742, 1917, 2333, 2417, 3133, 3610, 3617, 3870), MEDIUM default | No (MEDIUM) unless a caller passes higher (not traced) | 0 |
| `Security auto-follow` | security.py (1671), variable severity | May | 0 |
| `Unknown person alert notification`, `Entry notify: <ENTITY_ID>`, `Entry investigate: <ENTITY_ID>`, `Security alert notification: <ENTITY_ID>`, `Lock check retry cap notification`, `Periodic lock check notification`, `Lock check unavailable device notification` | security.py `NotificationAction(description=...)` (1340, 1357, 1792, 1805, 1822, 1885, 1902, 2142, 2168, 2188) via manager.py (1170); ALERT_HIGH maps to CRITICAL (security.py:235, 1864) | May | 0 |
| `Presence wake-backstop fired` | presence.py (7465), MEDIUM | No | 0 |
| `Zone monitoring pager leak` | zone_monitoring_tripwire.py (115), MEDIUM | No | 0 |

### 4.7 Housekeeping and diagnostics

| Title template | Source (line) | Reach? | DB |
|---|---|---|---|
| `URA settings may not have re-applied` | cm_rebind.py (419), MEDIUM | No | 0 |
| `NM suppression not restored across restart` | switch.py (5377), HIGH | No | 0 |
| `Camera stream dead: <ROOM>`, `Camera dead <N> min: <CAMERA>`, `NVR down, twin covering: <CAMERA>`, `Exit lights still on: <ROOM>`, `Event loop stalled (<N>s)`, `TOU rate file rejected — using built-in PEC rates`, `Governed ...` | coordinator.py (3614, 3709, 7394), camera_twin_health.py (873, 910, 972), _loop_stall_watchdog.py (213), `__init__.py` (4195); stuck-signal path, severity default MEDIUM (HIGH for `Exit lights still on`) | No on this install | 0 |
| `Stuck signal: <KIND>` (KIND seen in code: `chatter`, `dutycycle_excluded`, `p22_bed_cap`, `room_name_desync`, `actuator_flap_quarantine`, `camera_stuck`, `sleep_raw_hold`, `zone_hold_all_away`, `guest_stay_long`, `room_rule_silent`, `music_follow_silent`, `egress_edge_anchor_zero`, `crossing_vision_*`, others; some KIND values come from variables) | `_stuck_signal_nm.py` `fire_stuck_signal` (227, default `f"Stuck signal: {kind}"`) | No on this install (severity LOW, MEDIUM or HIGH; no CRITICAL literal; two callers pass a variable severity: music_following.py:2178, person_sighting.py:918, not traced) | 0 |
| `Stuck signal: max_active_failsafe — <ROOM> (<N> min)`, `Stuck signal: ble_hold_cap — <ROOM> (<N> min)` | coordinator.py (256, 303), MEDIUM | No | 0 |
| `Stuck signal recovered: <KIND>` | _stuck_signal_nm.py (436), LOW | No | 0 |
| `Chattering sensor: <ROOM> — <ENTITY_ID>`, `WOULD quarantine sensor (shadow): <ROOM> — <ENTITY_ID>` | coordinator.py (4089), MEDIUM | No | 0 |
| `Calibration silent: <DECISION_ID>`, `Calibration has no labels: <DECISION_ID>`, `False actions rising: <DECISION_ID>`, `Set a confirm entity` (and graduation or undo page titles from the same module; not enumerated) | decision_calibration.py (2029-2060) -> manager.py `_calibrator_notify` (612), MEDIUM | No (MEDIUM) | 0 |

## 5. Cross-check against what was really sent

Query (read-only URI, 2026-12-27 18:0x CST): `select title, channel, coordinator_id, delivered, dry_run, count(*), min(timestamp), max(timestamp) from notification_log where (channel like '%imessage%' or channel like '%whatsapp%') and timestamp > datetime('now','-180 days') group by 1,2,3,4,5`.

- **History window.** The `notification_log` table holds 8231 rows from 2026-11-27T23:23Z to 2026-12-28T00:01Z (about 31 days). A 180 d window therefore equals the whole table. Anything older than 2026-11-27 is unknown. Do not read "0" in section 4 as "never sent", only as "not sent in the last 31 days".
- **Distinct iMessage or WhatsApp templates seen (numbers templated):** 11 plus the 3 audit forms below.
  - `Perimeter Alert — Person Detected` (1277 rows)
  - `Perimeter Alert — Person Escalated` (163)
  - `Envoy write not applied: <SURFACE>` (78)
  - `Generator Running` (38)
  - `URA Optimizer — <DIMENSION>` (17)
  - `Envoy write reverted: <SURFACE>` (14)
  - `Envoy write self-heal loop: <SURFACE>` (5)
- All were `dry_run=0`. All were logged at severity CRITICAL (the one HIGH-severity set of `Envoy write ...` rows, 2026-12-23, went to companion only).
- **Every title seen is in the code list in section 4.** No title in the DB was missing from the code enumeration.
- **Not found in the DB although the code can send them:** `All clear`, `URA`, `URA Daily Summary`, `URA Test Notification`. Digest, reply and all-clear sends are not logged to `notification_log` under their own titles, so the DB cannot confirm them. Tendril should assume they exist.
- **Scope of the DB view.** A row exists only for sends made through the main `async_notify` loop (lines 3085-3175). The life-safety combined round, repeat loops, `_ls_send_text`, `_send_reply` and `_deliver_digest` do not write per-send rows.
- **`[ACK] ...`, `[CLEARED] ...`, `[STALE] ...` rows are log-only, never sent.**
  - All three are written by `_emit_audit_row` (notification_manager.py:10167), which writes via `database.log_notification` with `message="[audit]"` and does not call any channel helper. Titles: `[ACK] <ORIGINAL TITLE> (created_at=<ISO TIMESTAMP>)` (line 7378), `[CLEARED] <ORIGINAL TITLE>` (5327), `[STALE] <ORIGINAL TITLE>` (11021, 11111).
  - The `channel` on an `[ACK]` row is the channel the person acknowledged FROM (30 rows: 29 `imessage`, 1 `button`), which is why `[ACK]` rows appear in an `imessage` filter. Rows are pre-acknowledged (`acknowledged=1`).
  - In the DB: 30 `[ACK]` rows, 0 `[CLEARED]`, 0 `[STALE]`.
  - A consumer reading the log should exclude titles starting with `[`.

## 6. Prefixes and bracketed forms

| Form | Where | On the wire? |
|---|---|---|
| `[ACK] <TITLE> (created_at=<ISO>)`, `[CLEARED] <TITLE>`, `[STALE] <TITLE>` | DB audit rows only (7378, 5327, 11021, 11111) | No |
| `[dry-run] ack announce` | `_log_dry_run` title for a TTS ack (notification_manager.py ~8715) | No (log only) |
| `TEST safety alert: ...` | safety.py test service | Yes if CRITICAL |
| `WOULD quarantine sensor (shadow): ...` | coordinator.py (4089) | Only at MEDIUM or above reaching a channel; not on this install |
| WhatsApp `*...*` bold wrapper | `_send_whatsapp` | Yes, every WhatsApp send |

## 7. Sends with no title, or whose first line is not a title

- **Reply text (menus, status, describe, acknowledgements).** Title is the fixed string `URA` (8961, 8968), so the first line is `URA` (iMessage) or `*URA*` (WhatsApp) and the answer text follows. It is a title, but a generic one, and it is the only family that is a direct answer to a human message.
- **Digest with a life-safety line.** The first BODY line may be `Still unacknowledged: ...` rather than the date line (section 2, item 4). The title line itself is still `URA Daily Summary`.
- **Standalone `All clear` body lines.** First body line starts `All clear: <LABEL> ...` (title `All clear` above it), so the first TWO lines both begin with "All clear".
- **Image sends.** `snapshot_path` / `snapshot_url` add an attachment. The text still carries the normal title as its first line. No image-only or attachment-only send was found in `notification_manager.py`.
- **No blank-title sends found.** The `title` argument is always a string. A caller can pass an empty string (`data.get("title", "")` defaults at 5765, 5945), which would send a blank first line. I found no live caller that does.
- **Not in these channels but in the same file:** TTS and persistent-notification titles (`Notification channel dead: <CHANNEL>` is also a persistent notification, line 12241). They never reach iMessage or WhatsApp by that route.

## 8. Oddities

1. **"Severity used as a title" and "`low` used as a title" are NOT real.** An AST scan that matches a wrapper by name flagged `energy_dtg.py:178` (`self._notify(title, message, severity)`) and `energy_rte_measure.py:293` (`... "low"`) because security_garage_auto.py also has a function named `_notify` whose third parameter is `title`. Reading the code: energy.py:463 and 477 inject `lambda t, m, sev: self._send_nm_alert(title=t, message=m, severity=sev)`, and DTG and RTE pass real titles (`Battery export schedule not responding` etc.) with the severity as the third argument. No title is a severity string.
2. **Safety titles embed the whole hazard message.** `Safety alert: <HAZARD MESSAGE>` varies with every reading (values change per send: `Low humidity: 29.99% ...` vs `30.0% ...`), so a consumer must prefix-match `Safety alert: `, not match the full line. Because the title varies, the NM dedup key `coordinator:title:location` can also vary.
3. **Titles built from `NotificationAction.description`** are internal descriptions that happen to be the title (`Entry notify: <ENTITY_ID>`, `Security alert notification: <ENTITY_ID>`, `Lock check retry cap notification`). They contain raw entity ids and read like log text.
4. **Titles can contain a person's display name** (`<NAME> arrived`, `Garage may be locked after <NAME> got home`). Unknown people appear as `Someone arrived` / `Someone left`. A template must treat the leading word as a variable.
5. **The same alert changes title on escalation:** `Perimeter Alert — Person Detected` becomes `Perimeter Alert — Person Escalated` (a deliberate second dedup key, lines 1928-1932). A consumer counting "alerts" by title will see two families for one visit.
6. **Combined life-safety rounds use the headline alarm's title, so the title may not name the thing that is now cleared or additionally active** (`Also unacked:` and `All clear:` live in the body). Do not infer "one alarm" from the title.
7. **Severity of write-verify titles changed on 2026-12-23** (CRITICAL before, HIGH since), so the same title stopped reaching iMessage and WhatsApp on this install. `Envoy write not applied: ...` is therefore not a stable "will always arrive" title.
8. **A title seen in code but never in the 31-day DB** does not mean it is dead. Many families are below the CRITICAL channel threshold on this install and reach a phone only through the digest.
9. **Two near-identical test titles:** `URA Test Notification` (notification_manager.py:11334) and `URA test notification` (button.py:678). Match case-insensitively if you want both.

## 9. Read-first / Files consulted

- `custom_components/universal_room_automation/domain_coordinators/notification_manager.py` (send helpers 3812-4380, async_notify routing 2836-3175, life-safety rounds 5655-5975, repeat loop 7020-7110, replies 8950-8975, channel gating 9180-9560, 10240-10270, digest 10440-10720, test 11334, 12433, 12541)
- `manager.py:1170`, `safety.py:2884-3135`, `perimeter_alert.py`, `button.py`, `energy.py`, `energy_write_verify.py`, `energy_dtg.py`, `energy_rte_measure.py`, `optimization.py`, `hvac*.py`, `security*.py`, `transit_validator.py`, `_stuck_signal_nm.py`, `coordinator.py`
- Live: HA `.storage/core.config_entries` (NM severity thresholds, key names only for person records), `notification_log` table (read-only URI)
- This is a plumbing reference, not an HVAC or presence topic, so the STATE_OF_PLAY docs were not read.
