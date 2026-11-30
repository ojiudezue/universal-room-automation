# v5.108.43: ignore inbound messages from the operator's Factotum agent (NM-INBOUND-IGNORE-AGENT-PREFIX-1)

Released 2026-11-30. PATCH bump. Tier 1.

## Why

Factotum (the operator's personal agent) now messages the operator through `bluebubbles.send_message`, about once a
day plus the odd urgent page, each starting "🧭 Factotum:". BlueBubbles can sync outbound messages back as inbound
(the 2026-08-05 echo incident), and the WhatsApp self-chat is NM's command channel. NM's echo rail only recognises
NM's own sends, so a reflected Factotum message could reach the command parser and silence alerts, acknowledge a
CRITICAL or match a safe word.

## What changed

`domain_coordinators/notification_manager.py`: `_process_inbound_reply` drops any inbound whose stripped text starts
with a prefix in `NM_INBOUND_IGNORE_PREFIXES`, after the echo rail and before any command parse, logging or reply.
The drop is counted as `by_command.agent_prefix` and in the per-channel inbound totals.

## Knobs

| Knob | Default | Rung | Note |
|---|---|---|---|
| `NM_INBOUND_IGNORE_PREFIXES` | `("🧭 Factotum",)` | module constant | narrows the command trust boundary; `()` turns it off |

## Review

Tier 1: one adversarial review; mutation drill (drop disabled → 10 of 13 new tests red); full-suite name-diff vs develop.

## Known limits

- The prefix must arrive intact; Factotum owns sending it verbatim.
- Not a security boundary against a third party typing the prefix: such a message is simply ignored, never acted on.

## Live validation

Pending deploy.
