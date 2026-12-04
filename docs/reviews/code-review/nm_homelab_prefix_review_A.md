# Review A: NM-INBOUND-IGNORE-AGENT-PREFIX-1 (HomeLab prefix + long/multi-line unknown suppression)

Branch `fix/overnight-1202-nm-homelab-prefix`, commit 6c3f23d69. Diff base is the merge-base with develop.
Framing A: local correctness, command trust boundary, edge cases.

## Verdict: SHIP (no CRITICAL/HIGH)

## Findings

| # | Sev | Where | Finding | Bug class |
|---|-----|-------|---------|-----------|
| A1 | LOW | notification_manager.py:4905-4918 | A real command typed with an internal newline (for example "1" plus a stray second line, or iMessage text with a quoted line) was never matched before this change either: matching is exact on `raw_text.strip().lower()` (:4576, RESPONSE_COMMANDS.get / _match_safe_word equality). The only change is the feedback: before, the sender got "Unknown command..."; now there is no reply. During a CRITICAL alert, a mangled multi-line ack now fails silently where before the sender was prompted to retry. Behaviour accepted by the operator decision of 11-12. A short single-line typo still gets a reply. Optional mitigation: exempt the suppression while `_alert_state` is CRITICAL. | Feedback loss (UX), not a command-loss defect |
| A2 | INFO | notification_manager.py:4563-4574 | Someone typing a message that starts with "🏠 HomeLab" is dropped before the kill switch, describe, commands and safe word. Fail-safe: no state changes and no reply. Counted under `agent_prefix`. Same shape as the existing Kuma prefix. | n/a |

## Checks that cleared

- **Ordering:** the length/newline guard sits after has_context (:4897) in the final unknown branch, after every command, safe-word, window, ack, silence, help, describe and diag branch. No recognised input reaches it. The prefix drop sits next to the echo rail, as the Kuma prefix already did.
- **Normalisation:** commands match on `raw_text.strip().lower()`; the guard tests `raw_text.strip()`. Trailing or leading newlines and whitespace are stripped in both places, so "ack\n" still acks. Only internal newlines or more than 80 characters after the strip trigger suppression.
- **Audit row:** `_log_and_reply(send=False)` still calls `log_inbound` (parsed_command `unknown_suppressed`, empty response) and dispatches the entity update. It neither sends nor stamps `_last_reply_at`, so it cannot use up the rail-2 window of a later real reply.
- **Counter:** `unknown_suppressed` goes through `.get(…, 0)`. The only reader is a dict copy (:1207), so a new key is safe.
- **Kill switch:** `NM_UNKNOWN_REPLY_MAX_LEN = 0` restores reply-to-all (`> 0` guard).
- **Echo of the new reply:** the reply is 86 characters, over 80, so a reflected copy that got past rail 1 would be suppressed rather than loop.
- **Golden fixture:** all 108 changed lines (36 entries x 3 lines) change only the unknown reply text. No `ret` or command-shape changes.

## Tests
`pytest -k "nm_ or notification" -n 4`: 1012 passed, 6 skipped.

## Stats
| Sev | Found | Fixed | Deferred |
|-----|-------|-------|----------|
| CRITICAL/HIGH/MEDIUM | 0 | 0 | 0 |
| LOW | 1 | 0 | 1 (operator-accepted behaviour) |
