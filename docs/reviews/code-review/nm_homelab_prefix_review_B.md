# Review B: NM-INBOUND-IGNORE-AGENT-PREFIX-1 (branch fix/overnight-1202-nm-homelab-prefix, 6c3f23d69)

Framing B: consumers of the changed data, async/cross-path. Diff base = merge-base with develop.

## Findings

| Sev | Where | Finding |
|---|---|---|
| none | | No CRITICAL/HIGH/MEDIUM. |
| LOW (info) | notification_manager.py:693-695 | `unknown_suppressed` is absent from the initial counter dict, so the `by_command` attribute lacks the key until the first suppression. Same as the existing `echo` / `agent_prefix` keys (:4554, :4571). No reader assumes fixed keys. No change needed. |

## Consumer checks (all clear)

- `_inbound_by_command`: readers are the `inbound_by_command` property (:1205, returns a dict copy) and `sensor.py:9799` (`by_command` attribute, passes the dict through). No fixed-key reset loop exists (the only other write is the init-time `diag=0` at :724). A new key cannot break anything.
- `notification_inbound.parsed_command`: written only via `database.log_inbound` (database.py:5259). No in-repo reader filters on its values. `unknown_suppressed` is a new free-text value and does not collide with `unknown`.
- `send=False` (:5220): it still logs the DB row, still resolves `alert_id`, and still dispatches `SIGNAL_NM_ENTITIES_UPDATE`. It skips only the send and the rail-2 `_last_reply_at` stamp, which is correct: no send, so no stamp. A suppressed text cannot consume a later ack's reply window.
- Rate limit: the suppressed branch returns before the rail-2 block, so `NM_REPLY_MIN_INTERVAL_S` does not interact. The short `unknown` path is unchanged.
- Echo: `_send_imessage` / `_send_whatsapp` record the outbound body after a successful dispatch (:2921, :3021), so rail 1 drops the reply's own echo. Defense in depth: `NM_UNKNOWN_REPLY_TEXT` is 86 chars, which is over 80, so even a missed echo lands in the suppressed branch and cannot loop.
- `help` routing: the parse map at :262 sends help, ? and h to `help`. With diag on, the menu line is appended (:4886). With diag off, the base text is sent. The silence gate exempts `help` (:4682). The new reply text names only `help`, never `diag`, so it is correct under both flag values.
- Existing "Unknown command" strings in tests (test_nm_echo_guard, test_nm_inbound_whatsapp) are synthetic echo payloads and do not depend on the reply text.

## Tests
`-k "nm_ or notification"`: 1012 passed, 6 skipped.

## Verdict: SHIP
