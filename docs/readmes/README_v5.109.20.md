# URA v5.109.20: WhatsApp alerts from the second line

Card NM-WHATSAPP-SECOND-LINE-SENDER-1. Plan: `docs/planning/PLANNING_nm_whatsapp_second_line_sender.md` (Tier 2,
operator-elevated to three framing-disjoint reviews). Plan review:
`docs/reviews/code-review/PLANREVIEW_nm_whatsapp_second_line_sender.md`.

## Why
URA WhatsApp alerts were sent from the operator's own number into the self-chat, and self messages don't make the
phone notify. Operator 2026-12-27: "I thought we agreed the messages would start coming from the second number to alert
me. Self messages don't page. Should be config." Decisions: "Alerts only and safe word only"; "On at deploy".

## What
- **D1 option.** Notifications step, "WhatsApp sending line" (`nm_whatsapp_sender_entry`, rung 2). The dropdown lists
  "Default (first bridge)" plus each `wa_bridge` config entry by title, and stores the entry id. Hidden when the install
  has no `wa_bridge` entries (Wigton). A stored id that no longer exists shows as Default. The key is not in
  `OPTIONS_RELOAD_SUPPRESS_KEYS`, so a save reloads the CM entry and NM rebuilds with the new line.
- **D2 send (alerts only).** `_send_whatsapp` is the single WhatsApp send site. Its alert callers (`async_notify`,
  `_send_on_channel`, `_ls_send_text`, `_ls_round_send_combined`, `_repeat_alert`, `_deliver_digest` x2,
  `async_test_notification`) leave `sender_entry=None`, which applies the option: top-level `config_entry_id` when it
  names a LOADED `wa_bridge` entry whose bridge is not known-down. Its one reply caller, `_send_reply`, passes the line
  the inbound arrived on (fix-up B1): a self-chat command's reply (diag menu, status, unknown reply, ack confirmation)
  goes out on the main line with no `config_entry_id`, exactly as before; the second-line safe-word confirmation goes
  out on the second line. Unset or `"default"` leaves every payload byte-identical to before. If the line can't be
  used, the send goes out once via the default line with a WARNING (once per state change), sets
  `channel_health.whatsapp.sender_fallback`, and raises a HIGH `stuck_signal` (`nm_whatsapp_sender_fallback`).
  `whatsapp_sender_fallbacks` counts fallback SENDS that went out (a fallback whose default send was then skipped or
  failed is not counted). Boot ordering (fix-up B2): while HA is not yet running, or within
  `NM_WHATSAPP_SENDER_BOOT_GRACE_S` (rung 1, 120 s) of NM setup, a fallback is logged at INFO and sent via the default
  line but does not page and consumes neither the local state latch nor the per-day stuck-signal latch, so a real
  fallback after the grace still pages. `wa_bridge` was NOT added to `after_dependencies`: the 2026-06-12 Envoy
  incident showed a slow/dead after-dependency strands URA setup. When the line is usable again after a paged
  fallback, NM logs "usable again", stamps `channel_health.whatsapp.sender_recovered_at`, and fires the paired
  `fire_stuck_signal_recovered`. A `ServiceValidationError` from the call is retried `NM_WHATSAPP_SENDER_RETRY` = 1
  time without the key. wa_bridge 3.6.0 raises it only before sending (`/config/custom_components/wa_bridge/__init__.py`:
  `_resolve_bridge` lines 77-106 raises for an unknown or unloaded `config_entry_id`; `handle_send_message` calls it
  first via `bridge_for`, and its only other SVE is the `expiration` check at line 183, also before
  `bridge.send_message`; no other wa_bridge file raises SVE, grep 2026-12-27), so the retry cannot double-send. The
  2.x `whatsapp` domain ignores the option. `_wa_bridge_ready` takes the sender entry, so a down main bridge does not
  block a send on a usable second line.
- **D3 inbound.** On the sending line, a direct message delivered to the configured entry (event
  `config_entry_id` == option, `fromMe` not truthy: any truthy value is rejected, fix-up C LOW-1) is acted on only when the sender is a configured person under a strict
  digits-only matcher (at least 10 digits) and the body is that person's safe word: bare, or the window form in range
  (or over cap for an authorised sender, who gets the cap hint). Anything else increments `second_line_ignored` and
  gets no reply of any kind. The self-chat command set is unchanged. Legacy `message`/`phone` keys are honoured only
  on events without a `config_entry_id` (fix-up C LOW-3 / B5), so a bridge event carrying them goes through the same
  line / fromMe / safe-word gates.
- **D4 display.** NM diagnostics sensor: `whatsapp_sender_entry` (id + title) and `whatsapp_sender_fallbacks`. The
  inbound sensor's `by_command` shows `second_line_ignored`.

## Tests
`quality/tests/test_nm_whatsapp_second_line.py` (57 test functions, 83 cases with parametrisation) drives the real
`_send_whatsapp`, `_handle_whatsapp_reply` with the scheduled `_process_inbound_reply`, the real options-flow step and
the real CM update listener. Every plan test name is present. The build's per-site mutation table lives in its build
report and is not committed; review C re-ran three of its sites (S9, S10c, S11) and the fix-up drill table (15 sites,
all RED) is in `docs/reviews/code-review/v5.109.20_nm_whatsapp_second_line_B.md`. `test_nm_echo_guard.py`: the
`_wa_bridge_ready` stub takes the new optional argument, and three source-grep tests
(`test_process_inbound_checks_echo_before_command_parse`, `test_send_reply_routes_through_recording_senders`,
`test_echo_drop_counts_in_inbound_telemetry`) were converted to behavioural tests.

## Deploy step (Madrone)
1. Before setting: record the 7-day NM WhatsApp send count from the NM delivery log (daily count goes here):
   `TBD at deploy`.
2. Set the option to `01M8Q2H4JP1MY1M7TS3CCD771M` ("WhatsApp 2") through the CM options flow REST API (plan §10):
   open the flow, pick `coordinator_notifications`, submit its current values plus the sender entry, and echo each
   following NM step's pre-filled values until `create_entry`.
3. Confirm `core.config_entries` CM options hold the id and the HA log shows one CM reload.

## Live acceptance (prospective; replace with a Validated table after restart)
1. Before the option is set, a test notification arrives as before (self-chat). No sender log lines.
2. After the option is set, a test notification arrives from ..7544 and the phone sounds (operator confirms). No
   fallback warning; `whatsapp_sender_fallbacks` = 0; `whatsapp_sender_entry` shows WhatsApp 2.
3. Fire check: each of the operator's next messages to ..7544 (Hermes traffic) increments `second_line_ignored`. URA
   sends nothing back: no NM delivery-log row and no "Sorry, I didn't understand" in that chat.
4. The safe word typed in the ..7544 chat during a test alert: ack recorded once, and the confirmation arrives in the
   same chat (payload carries `config_entry_id` = WhatsApp 2).
5. Self-chat on the main line: `diag` still returns the menu IN THE SELF-CHAT (not in the ..7544 chat).
7. Restart with the option set: no `nm_whatsapp_sender_fallback` page during boot (at most an INFO "during startup"
   line).
6. Fallback (operator-approved, not during sleep): disable WhatsApp 2 briefly. A test notification still arrives
   (self-chat), a WARNING is logged, `whatsapp_sender_fallbacks` = 1, and the HIGH stuck_signal reaches a non-WhatsApp
   channel. Re-enable it, and the next send comes from ..7544 again.

## Not done
- Nothing from the plan deferred. Fix-up round 1 dispositions are in the three review records.
- Review C LOW-2 (strict matcher compares the last 10 digits only) is deferred: the attacker would still need the safe
  word and a WhatsApp number cannot be spoofed; tracked in review C's disposition table.
- One addition beyond the plan text: the second-line window pre-check also drops a bad window shape (`duke 0m`), a
  window form while `NM_SAFEWORD_WINDOW_ENABLED` is False, and an over-cap request from an unauthorised sender. In each
  of these cases `_process_inbound_reply` would otherwise send its unknown reply, which INV-SILENT forbids.
