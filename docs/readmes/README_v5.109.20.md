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

`_send_whatsapp` now caps ALERTS on a non-default sender line: `NM_WHATSAPP_LINE_MIN_GAP_S` = 30 and
`NM_WHATSAPP_LINE_MAX_PER_HOUR` = 20 (rung 1 module constants; 0 disables that limit) over a sliding 3600 s window,
per line, in memory (a restart resets it). The main self-chat line is never capped, nor is a send that fell back to it.
Replies (the second-line safe-word confirmation) are exempt. Life-safety sends (severity >= HIGH and
`is_life_safety_hazard`, plus the LS repeat rounds, LS floor fallback and LS all-clears) are NOT uncapped (operator
2026-12-27, "Looser cap, 1/10 s and 60/h"): `NM_WHATSAPP_LINE_LS_MIN_GAP_S` = 10 and `NM_WHATSAPP_LINE_LS_MAX_PER_HOUR`
= 60, so a flapping smoke/leak sensor cannot burst the line; push, Pushover and speakers stay uncapped. Both classes
check ONE per-line window of real sends, so life-safety sends also count toward the ordinary 20/hour. Over cap: no
WhatsApp send, `_send_whatsapp` returns False like a failed send, counted in `whatsapp_line_rate_limited` or
`whatsapp_line_rate_limited_life_safety` (NM diagnostics), DEBUG per skip, WARNING once per hour per class.

What a capped alert does per caller:

| Caller | Over-cap outcome |
|---|---|
| `async_notify` (immediate alert) | WhatsApp row logged as failed, other routed channels (push, iMessage) still send; if WhatsApp was the person's only routed channel the alert is held for the summary (`_queue_summary_row`), not lost |
| `_repeat_alert` slot loop (non-life-safety slot) | no WhatsApp repeat this round; other repeat channels unaffected; next round retries |
| digest (`_deliver_digest`) selected channels | WhatsApp does not count as sent; other selected channels still send; if WhatsApp was the only one, the digest counts as not delivered |
| digest legacy first-wins chain | falls through to iMessage |
| `async_test_notification` (channel=whatsapp) | test message skipped (result ignored) |
| life-safety callers (notify, repeats, floor, all-clear) | capped at 10 s / 60 per hour; WhatsApp skipped, push / Pushover / speakers in the same alert still send |
| replies | never capped |

No alert class reaches zero channels because of the cap except a non-life-safety digest/alert for a person whose ONLY
routed channel is WhatsApp; the immediate alert is then held for the summary, the digest is not delivered. No reroute
was built (flagged, not needed at the current 2-12/day volume).

## Tests

`quality/tests/test_nm_wa_rate_cap_live_option.py`, `quality/tests/test_nm_wa_rate_cap_repeat.py` drive the real
`_send_whatsapp`, `async_notify`, `_repeat_alert` (real sqlite DB), `_send_on_channel`, `_ls_send_text`. 24 per-site
source mutations, 23 RED (dropping the `gap > 0` guard is an equivalent mutant: `now - last < 0` is never true).
NM domain: 1,294 passed, 0 failed (before: 0 failed).

## Live acceptance (prospective)

1. Diagnostics: `sensor.ura_notification_manager_notification_diagnostics.whatsapp_line_rate_limited` and
   `whatsapp_line_rate_limited_life_safety` = 0 after restart.
2. Set the sending line to Default in options, then back to WhatsApp 2, without a restart: the diagnostics attribute
   `whatsapp_sender_entry` follows each save within one sensor update.
3. Over the next week, `whatsapp_line_rate_limited` stays small (expected 0 at 2-12 sends/day); any WARNING
   "WhatsApp sending line ... is rate-capped" names the line and reason.
4. No URA ERROR/Traceback in the log after restart.
