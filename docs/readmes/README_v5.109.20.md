# URA v5.109.20: WhatsApp sending-line rate cap + sender option applies without a restart

Card: NM-OPTIONS-STALE-UNTIL-RESTART-1
Card: NM-WHATSAPP-SECOND-LINE-SENDER-1 (residual: send-rate cap)

## Sender option read live (NM-OPTIONS-STALE-UNTIL-RESTART-1)

Saving "WhatsApp sending line" (`nm_whatsapp_sender_entry`) on 2026-12-27 did not show in NM diagnostics until an HA
restart. NM is built once in the integration entry setup (`__init__.py`, `NotificationManager(hass, cm_config)`) and the
CM reload does not rebuild it. NM does re-copy the CM options at the top of `async_notify` / `_repeat_alert`
(`_refresh_config`), so the gap was every read outside an alert: diagnostics, inbound line matching for the safe word,
test notifications and digests saw the old value until the next alert or a restart.

Fix: `_wa_sender_option` reads the live CM entry options through the existing `nm_cycle_a_knob` (REUSED,
`_nm_cycle_a.py:129`; its cache is flushed by the CM update listener at `__init__.py:8963`), falling back to
`self._config`. A save applies on the next send with no rebuild and no parent reload (parent reloads carry the watchdog
hazard). The README v5.109.19 / NM doc claim "a save reloads the CM entry and NM rebuilds with it" is corrected. The
sweep of every other `self._config` read (live vs as-of-last-alert) is in `docs/Coordinator/NOTIFICATION_MANAGER.md`;
only the sender option is changed in this release.

## WhatsApp sending-line rate cap

Alerts now leave on the second line (..7544), which WhatsApp banned once (12-06) about an hour after automated sends
began, and which also carries the operator's Hermes assistant. Measured: 2-12 WhatsApp sends a day lately, but a
100-in-one-hour peak on 12-21 (perimeter storm). The old homelab engine kept <= 1 per 30 s and <= 20 per hour.

`_send_whatsapp` now caps ALERTS on a non-default sender line (rung 1 module constants, 0 = that limit off):

- ordinary alerts: one per `NM_WHATSAPP_LINE_MIN_GAP_S` = 30 s to the same chat, `NM_WHATSAPP_LINE_MAX_PER_HOUR` = 20
  per line;
- life-safety (severity >= HIGH and `is_life_safety_hazard`, plus the LS repeat rounds, floor fallback and all-clears),
  operator 2026-12-27 "Looser cap, 1/10 s and 60/h": `NM_WHATSAPP_LINE_LS_MIN_GAP_S` = 10 s to the same chat,
  `NM_WHATSAPP_LINE_LS_MAX_PER_HOUR` = 60 per line. Push, Pushover and speakers stay uncapped.

The min gap is per (line, recipient chat), so one alert to several persons reaches all of them (Review B B-1). The
hourly caps count every send on the line in ONE sliding `NM_WHATSAPP_LINE_WINDOW_S` = 3600 s window: all recipients,
both classes and replies (replies are never capped but are counted). `NM_WHATSAPP_LINE_WINDOW_S = 0` turns off both
hourly caps. The slot is reserved before the bridge call and released if the send fails or falls back to the main line
(Review B B-2), so concurrent alert tasks cannot all pass. The main self-chat line and fallback sends on it are never
capped. In memory; a restart resets the window. Over cap: no WhatsApp send, `_send_whatsapp` returns False like a failed
send, counted in `whatsapp_line_rate_limited` or `whatsapp_line_rate_limited_life_safety`, DEBUG per skip, WARNING
once per hour per class naming the active limits. On token-bucket paths the bucket token is spent before the line cap
rejects (order documented, not changed; Review B B-3).

What a capped alert does per caller:

| Caller | Over-cap outcome |
|---|---|
| `async_notify` (immediate alert) | WhatsApp row logged as failed, other routed channels (push, iMessage) still send; if WhatsApp was the person's only routed channel the alert is held for the summary (`_queue_summary_row`), not lost |
| `_repeat_alert` slot loop (non-life-safety slot) | no WhatsApp repeat this round; other repeat channels unaffected; next round retries |
| digest (`_deliver_digest`) selected channels | WhatsApp does not count as sent; other selected channels still send; if WhatsApp was the only one, the digest is DELAYED to the next flush (flush time not advanced, rows not marked), not lost |
| digest legacy first-wins chain | falls through to iMessage |
| `async_test_notification` (channel=whatsapp) | test message skipped (result ignored) |
| life-safety callers (notify, repeats, floor, all-clear) | capped at 10 s / 60 per hour; WhatsApp skipped, push / Pushover / speakers in the same alert still send |
| replies | never capped |

No alert is lost because of the cap. For a person whose ONLY routed channel is WhatsApp, a capped immediate alert is
held for the summary and a capped digest is delayed to the next flush. No reroute was built (flagged, not needed at
the current 2-12/day volume).

## Tests

`quality/tests/test_nm_wa_rate_cap_live_option.py`, `quality/tests/test_nm_wa_rate_cap_repeat.py` drive the real
`_send_whatsapp`, `async_notify`, `_repeat_alert` (real sqlite DB), `_send_on_channel`, `_ls_send_text`. 36 per-site
source mutations across three rounds, 35 RED (dropping the `gap > 0` guard is an equivalent mutant: `now - last < 0` is never true).
NM domain: 1,305 passed, 0 failed (before: 0 failed).

## Live acceptance (prospective)

1. Diagnostics: `sensor.ura_notification_manager_notification_diagnostics.whatsapp_line_rate_limited` and
   `whatsapp_line_rate_limited_life_safety` = 0 after restart.
2. Set the sending line to Default in options, then back to WhatsApp 2, without a restart: the diagnostics attribute
   `whatsapp_sender_entry` follows each save within one sensor update.
3. Over the next week, `whatsapp_line_rate_limited` stays small (expected 0 at 2-12 sends/day); any WARNING
   "WhatsApp sending line ... is rate-capped" names the line and reason.
4. No URA ERROR/Traceback in the log after restart.

## Validated 2026-12-27 (Madrone restarted 17:02 CST, Wigton 17:11 CST)
| Criterion | Result | Evidence |
|---|---|---|
| Installed at both houses | PASS | marketplace install v5.109.20; on-disk manifest 5.109.20 at both; `_wa_line_allow` present in the installed notification_manager.py |
| No URA errors after restart | PASS | supervisor log scan at both houses: no `universal_room_automation` ERROR/Traceback from this release (one pre-existing exterior-seam WARNING at Madrone, unrelated) |
| New diagnostics exported | PASS | `sensor.ura_notification_manager_notification_diagnostics`: `whatsapp_line_rate_limited` = 0, `whatsapp_line_rate_limited_life_safety` = 0 at both houses |
| Sending line read live at Madrone | PASS | diagnostics `whatsapp_sender_entry` = WhatsApp 2 straight after boot; fallbacks 0 |
| Wigton unaffected | PASS (as expected) | `whatsapp_sender_entry` = None there, so no line is capped |
| Option save applies without restart | PENDING operator/organic | needs an options-flow save of the sender line; not changed on the operator's behalf |
| Cap trips under a real burst | PENDING organic | in-suite only (per-chat gap, hourly caps, concurrency, release); a live storm is the first real proof. Counter climbs above 0 and alerts still reach push |

Full suite on merged develop: 26,880 passed, 3 failed. The three failures are the `test_nm_life_safety_slot_precedence.py` DB-ack tests, which also fail on the base without this change. Review records: `docs/reviews/code-review/v5.109.20_nm_wa_rate_cap_{A,B,B2}.md`.
