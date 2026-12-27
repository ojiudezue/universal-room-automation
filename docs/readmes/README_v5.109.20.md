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
- **D2 send.** `_send_whatsapp` (the single WhatsApp send site, nine callers) adds top-level `config_entry_id` when the
  option names a LOADED `wa_bridge` entry whose bridge is not known-down. Unset or `"default"` leaves the payload
  byte-identical to before. If the line can't be used, the send goes out once via the default line with a WARNING
  (once per state change), counts `whatsapp_sender_fallbacks`, sets `channel_health.whatsapp.sender_fallback`, and
  raises a HIGH `stuck_signal` (`nm_whatsapp_sender_fallback`). A `ServiceValidationError` from the call is retried
  `NM_WHATSAPP_SENDER_RETRY` = 1 time without the key. wa_bridge raises it before sending, so the retry cannot
  double-send. The 2.x `whatsapp` domain ignores the option. `_wa_bridge_ready` takes the sender entry, so a down
  main bridge does not block a send on a usable second line.
- **D3 inbound.** On the sending line, a direct message delivered to the configured entry (event
  `config_entry_id` == option, `fromMe` not true) is acted on only when the sender is a configured person under a strict
  digits-only matcher (at least 10 digits) and the body is that person's safe word: bare, or the window form in range
  (or over cap for an authorised sender, who gets the cap hint). Anything else increments `second_line_ignored` and
  gets no reply of any kind. The self-chat command set is unchanged.
- **D4 display.** NM diagnostics sensor: `whatsapp_sender_entry` (id + title) and `whatsapp_sender_fallbacks`. The
  inbound sensor's `by_command` shows `second_line_ignored`.

## Tests
`quality/tests/test_nm_whatsapp_second_line.py` (63 tests) drives the real `_send_whatsapp`, `_handle_whatsapp_reply`
with the scheduled `_process_inbound_reply`, the real options-flow step and the real CM update listener. Every plan test
name is present. Per-site source mutation: 28 sites, all RED (table in the build report).
`test_nm_echo_guard.py`'s `_wa_bridge_ready` stub was updated for the new optional argument.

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
   same chat.
5. Self-chat on the main line: `diag` still returns the menu.
6. Fallback (operator-approved, not during sleep): disable WhatsApp 2 briefly. A test notification still arrives
   (self-chat), a WARNING is logged, `whatsapp_sender_fallbacks` = 1, and the HIGH stuck_signal reaches a non-WhatsApp
   channel. Re-enable it, and the next send comes from ..7544 again.

## Not done
- Nothing from the plan deferred.
- One addition beyond the plan text: the second-line window pre-check also drops a bad window shape (`duke 0m`), a
  window form while `NM_SAFEWORD_WINDOW_ENABLED` is False, and an over-cap request from an unauthorised sender. In each
  of these cases `_process_inbound_reply` would otherwise send its unknown reply, which INV-SILENT forbids.
