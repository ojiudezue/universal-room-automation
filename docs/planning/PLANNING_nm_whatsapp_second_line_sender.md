# PLANNING — NM WhatsApp second-line sender (NM-WHATSAPP-SECOND-LINE-SENDER-1)

Card: NM-WHATSAPP-SECOND-LINE-SENDER-1 (approved 2026-12-22; operator 2026-12-27: "I thought we agreed the messages
would start coming from the second number to alert me. Self messages don't page. Should be config.")

**Goal.** URA WhatsApp alerts arrive FROM the "WhatsApp 2" bridge line TO the operator's main number, so the phone
notifies. Replies typed in that chat (safe word, ack, 1/2/3 menu, `diag`, silence) still work. The sending line is an
options-flow choice by config entry id; unset = today's behaviour.

Not HVAC, not presence. Identity model: not applicable (no F1-F5 fact produced or consumed; inbound maps a phone to a
configured NM person, as today).

---

## 0. Institutional context verified

### 0.1 Ground truth re-verified (2026-12-27)

| Fact | Evidence |
|---|---|
| Madrone has two `wa_bridge` entries: `01M6XT2S7DA4BWQ2GVF7SFVQA5` "WhatsApp" (main) and `01M8Q2H4JP1MY1M7TS3CCD771M` "WhatsApp 2" (..7544); neither disabled | `ssh ha` read of `.storage/core.config_entries` |
| wa_bridge 3.6.0. `wa_bridge.send_message` resolves the bridge from **top-level `call.data["config_entry_id"]`** (`bridge_for`, `__init__.py:165-166`). The brief's `data.config_entry_id` form is the **`notify.whatsapp`** service (`:354`, `:378`), which NM does not use. **Correction to the brief: put `config_entry_id` at the top level of the `send_message` payload.** | `/config/custom_components/wa_bridge/__init__.py:165-177` |
| `_resolve_bridge` (`:77-105`): explicit id -> that bridge, else `ServiceValidationError` ("not loaded" / "no such entry"); no id -> first loaded entry in config order (= main line today) | same file |
| Inbound event `whatsapp_message_received` is tagged by the bridge with `config_entry_id` and `instance` (entry title) (`_event_data`, `:476-481`, fired `:487`). The tag is set HA-side from the receiving entry, not from remote content, so a sender cannot forge it | same file |
| `whatsapp` 2.0.5 (2.x domain) is installed at Madrone with **no** config entries; its `__init__.py` has no `config_entry_id` handling (grep: only `entry.entry_id` bookkeeping, lines 38/67/83/239) | `ssh ha` grep |
| Wigton: `wa_bridge` 3.6.0 installed, **zero** `wa_bridge`/`whatsapp` config entries; URA is installed (entries exist) but disabled per memory `project_wigton_not_fully_configured` | `ssh wigton` read-only |

### 0.2 Prior-art scan (REUSE-or-BUILD)

Greps run: `grep -rn "_send_whatsapp(\|NM_WHATSAPP_SERVICE_DOMAINS\|wa_bridge\|whatsapp_message_received" custom_components/universal_room_automation`;
`grep -n "CONF_NM_WHATSAPP\|CONF_NM_PERSON_WHATSAPP" const.py`; `grep CONF_NM_WHATSAPP config_flow.py`. No `sender`/`entry_id`
WhatsApp key exists anywhere.

| Piece | Verdict | Where |
|---|---|---|
| Single WhatsApp service-call site | REUSE (only edit point) | `_send_whatsapp`, `notification_manager.py:3696-3781`; the call is `:3763-3767` |
| Domain pick (3.x then 2.x) | REUSE | `NM_WHATSAPP_SERVICE_DOMAINS` `:469`, pick `:3741-3745` |
| Pre-send readiness | REUSE + EXTEND (per-entry) | `_wa_bridge_ready` `:3791-3815` (checks "any loaded" / "any connected" across all bridges) |
| Channel health | REUSE | `_update_channel_health("whatsapp", ...)` `:3754`, `:3768`, `:3778` |
| Echo guard | REUSE unchanged | `_record_outbound_text` `:7454`, `_forget_outbound_text`, rail-1 `_is_self_echo` in `_process_inbound_reply` |
| Replay dedup | REUSE unchanged | `_is_whatsapp_replay` `:7302` (key = from, timestamp, body) |
| Inbound parse (self-chat only) | EXTEND | `_parse_whatsapp_event` `:7329-7365` |
| Phone -> person | REUSE | `_match_person_by_phone` `:7418` (last-10 digits of `CONF_NM_PERSON_WHATSAPP_PHONE`) |
| Inbound kill switch | REUSE | `NM_WHATSAPP_INBOUND_ENABLED` `:460` (rung 1) |
| Listener | REUSE | `notification_manager.py:2125-2128` (one listener; it sees events from every entry) |
| Options-flow step | REUSE step, NEW field | `async_step_coordinator_notifications`, `config_flow.py:9675`, WhatsApp fields `:9746-9756` |
| `CONF_NM_WHATSAPP_SENDER_ENTRY` | **NEW** — no equivalent in `const.py` (only `_ENABLED` `:5160`, `_SEVERITY` `:5161`, person phone `:5177`) | `const.py` next to `:5161` |

Send sites — all funnel through `_send_whatsapp` (no other WhatsApp `send_message` call in the integration):
`:3013` (main dispatch), `:5260`, `:5448`, `:6600`, `:8394` (diag menu reply, `menu_safe=True`), `:9433`, `:10112`, `:10141`
(daily summary), `:10784`. **One edit inside `_send_whatsapp` covers all nine; no call site changes.** Builder re-greps
`_send_whatsapp(` and `"send_message"` before build; a new direct call is a plan defect.

Docs/memory consulted: card body (all fields, kanban.data.yaml:33410); `feedback_alert_latency_over_precision`,
`feedback_registry_not_name_guessing`, `feedback_portability_imperative`, `project_nm_bb_wa_audit_2026_05_30`;
related cards PERIMETER-ALERT-STORM-AWAY-1, NM-BB-CHATGUID-SELFSEND-1, NM-DIAG-WHATSAPP-COMPANION-LIVE-CHECK-1.
Tests that exist: `quality/tests/test_nm_inbound_whatsapp.py`, `test_nm_whatsapp_truth.py`.

### 0.3 Config-first

No setting does this today: NM's payload has no entry id, so the bridge always picks its first loaded entry (main).
Reordering wa_bridge entries would also move homelab-notify/Hermes defaults and is not durable. Code is required; the
operator asked for it to be a config choice.

---

## 1. Falsifiable invariants

- **INV-SEND.** With the sender option unset, every `send_message` payload NM emits is byte-identical to today (no
  `config_entry_id` key). With it set to entry E and E loaded, every NM WhatsApp send carries `config_entry_id=E`. With
  it set and E not loaded/absent, the send still goes out via the default entry, once, with a WARNING and a counter —
  never zero sends, never two sends.
- **INV-TRUST.** An inbound WhatsApp message is parsed as a command only if (a) it is the self-chat (today's rule), or
  (b) its event `config_entry_id` equals the configured sender entry AND its `from` digits resolve via
  `_match_person_by_phone` to a configured NM person. A message from any non-person number, on any entry, and any
  non-self message on the main entry, is never a command.
- **INV-ONCE.** One operator reply in the second-line chat is processed at most once (the main entry's possible
  outgoing copy is not a second command).

Reviewer should try to break: sender set + reply arriving on main entry as fromMe copy; family member with a configured
phone messaging the main number; stranger messaging ..7544; option pointing at a deleted entry; 2.x-only install.

---

## 2. Producer / consumer checks

**Value: sending entry id.** Producer = options field, validated at read time against
`hass.config_entries.async_get_entry(id)` with `domain == "wa_bridge"` (registry, never title). Consumers:
`_send_whatsapp` payload (trust: decides which line pages), `_wa_bridge_ready` (gate), inbound rule (b) (trust boundary).
Display: diagnostics/channel-health attribute `whatsapp_sender_entry` + `whatsapp_sender_fallbacks` count.

**Value: inbound `config_entry_id`.** Producer = wa_bridge `_event_data` (`:479`), set from the receiving entry; healthy on
3.6.0. Absent on 2.x events -> rule (b) never matches -> today's behaviour.

**Fire check.** Today rule (b) has fired zero times by construction (non-self is dropped). After ship, the operator's
first reply must show one `_process_inbound_reply(..., "whatsapp", ...)`. Trip-wire: count `whatsapp_sender_fallbacks`;
an anomaly to NM-via-other-channel (Pushover/iMessage) when fallbacks > 0 in an hour, since a fallback means alerts went
silent again.

**Forward trace.** Second-line inbound -> `_process_inbound_reply` -> ack / safe word / silence / diag menu, the same
action set iMessage and Pushover replies already reach for the same person. The diag menu reply goes out through
`_send_whatsapp(menu_safe=True)` (`:8394`), so it also leaves on the second line: the conversation stays in one chat.

---

## 3. Inbound trust rule — decision and why it does not widen to strangers

Today: self-chat only, because the bridge ran on the operator's own number and every non-self chat was personal
conversation (docstring `:7329-7346`). The second line is a dedicated alert number; nobody talks to it except to answer
URA (and Hermes, see below).

Rule (b): accept non-self when `event.config_entry_id == configured sender entry` AND `_match_person_by_phone(from)` is
a configured NM person. Why it is bounded:
1. The entry tag is set by HA from the receiving bridge, not by the message, so only messages genuinely delivered to the
   sender line qualify. Messages to the main number (personal chats, family) still need from == to.
2. A stranger's number does not resolve to an NM person -> dropped (same gate iMessage `:7392-7395` and Pushover use).
3. WhatsApp `from` is the server-authenticated JID; it cannot be set by the sender the way an SMS caller id can.
4. The widening is: a configured NM person (e.g. a family member with a WhatsApp phone) who messages the second line can
   now ack/silence/safe-word for themselves. That equals what they can already do by replying on iMessage or Pushover;
   commands stay per-person (`_get_person_safe_word(person_id)`). No new capability, one new path to it.
5. Kill switch: `NM_WHATSAPP_INBOUND_ENABLED=False` still drops all WhatsApp inbound; with the sender option unset rule
   (b) is unreachable.

Hermes (CT 114) also uses ..7544. A configured person messaging Hermes on that line would be parsed by URA too. Today's
parser treats unknown tokens as `unknown` replies (counter only); confirm in build that an unrecognised body produces no
outbound reply on WhatsApp (no reply loop with Hermes). If it does reply, gate the "unknown" reply off for rule-(b)
messages. Acceptance test below.

INV-ONCE: the operator's reply also exists on the main account as an outgoing message (from=main, to=..7544). If the
main entry emits it (fromMe; 0 of 1704 seen 2026-11-07), from != to and it is not on the sender entry -> dropped by
both rules. NM's own alert, seen by the main entry as incoming from ..7544, fails rule (a) and is on the wrong entry
for (b) -> dropped; it also hits echo rail 1 if ever accepted.

---

## 4. Deliverables

### D1: Sender-entry option (rung 2)
`CONF_NM_WHATSAPP_SENDER_ENTRY = "nm_whatsapp_sender_entry"` in `const.py`; default `""` = bridge default (kill switch:
clear it). Field in `async_step_coordinator_notifications` after WhatsApp severity: `SelectSelector` dropdown whose
options are `hass.config_entries.async_entries("wa_bridge")` as `{value: entry_id, label: title}` plus
`{value: "", label: "Default (first bridge)"}`. Label: "WhatsApp sending line" / "Send alerts from this WhatsApp
number so your phone notifies." If no wa_bridge entries exist (Wigton), the field is omitted. Add the key to the
NM config fingerprint (`:9060-9095`) only if it affects routing; it does not, so do not add it. Confirm the key is on
the CM reload-suppression allowlist so saving it does not reload the CM entry (memory: allowlist exists; builder greps).

- **Verify:** dropdown lists both Madrone entries by title, stores the entry id.
- **Test:** `test_nm_whatsapp_sender_option_lists_wa_bridge_entries`, `test_nm_whatsapp_sender_option_absent_without_entries`.
- **Live:** options flow shows "WhatsApp 2"; saved options hold `01M8Q2H4JP1MY1M7TS3CCD771M`.

### D2: Send via the chosen entry, with fallback
In `_send_whatsapp`, only when `wa_domain == "wa_bridge"` and the option is set:
- Resolve E. If E is a loaded `wa_bridge` entry and its bridge (`hass.data["wa_bridge"][E]`) is not in a known-down
  status, add `payload["config_entry_id"] = E`.
- Otherwise do not add the key (bridge default sends), log WARNING once per state change with the reason
  (`sender_entry_missing` / `sender_not_loaded` / `sender_down`), increment `_wa_sender_fallbacks`, and mark channel
  health degraded but still send. Alert latency over precision: a silent alert beats no alert.
- If the call with E raises `ServiceValidationError` (race: unloaded between check and call), retry once without the
  key. Exactly one extra attempt; echo seed handled as today (forget on final failure only).
- 2.x domain (`whatsapp`): never add the key (2.0.5 has no support); log once at INFO that the option is ignored.

`_wa_bridge_ready` gains an optional `entry_id`: when the sender is set and usable, readiness is that bridge's status;
when falling back, today's any-bridge logic. The ready check must not fail a send because the second line is down while
the main line is up.

- **Verify:** payload has `config_entry_id` only when set and usable; unset payload byte-identical to pre-cycle.
- **Test:** `test_wa_send_unset_payload_unchanged`, `test_wa_send_sets_config_entry_id`,
  `test_wa_send_falls_back_when_entry_not_loaded`, `test_wa_send_falls_back_when_entry_deleted`,
  `test_wa_send_retries_once_on_service_validation_error`, `test_wa_send_2x_domain_ignores_sender`,
  `test_wa_ready_uses_sender_bridge_status`, `test_wa_ready_main_up_sender_down_still_sends`.
  Discriminating: the fallback tests assert exactly one successful service call AND a fallback count of 1; a bug that
  drops the send (0 calls) or double-sends (2 calls) fails differently from a bug that silently omits the warning.
- **Live:** trigger a test notification (existing NM test button/service); it arrives as a message from ..7544 and the
  phone sounds. `command_trail`/log shows no fallback warning.

### D3: Inbound from the sender line (rule b)
Extend `_parse_whatsapp_event`: after the group filter and before the self-chat test, if the option is set,
`data.get("config_entry_id") == E`, and `from` digits are non-empty, return `(from_digits, body)`; the existing person
match in `_handle_whatsapp_reply` then enforces "configured person". Self-chat rule unchanged. Update the docstring and
the `NM_WHATSAPP_INBOUND_ENABLED` comment (":458 self-chat only" -> "self-chat, or the configured sender line from a
configured person").

- **Verify:** reply "1" in the ..7544 chat reaches `_process_inbound_reply(person, "whatsapp", "1")` once.
- **Test:** `test_wa_inbound_sender_line_from_person_accepted`, `test_wa_inbound_sender_line_from_stranger_dropped`,
  `test_wa_inbound_main_line_non_self_still_dropped`, `test_wa_inbound_wrong_entry_id_dropped`,
  `test_wa_inbound_sender_unset_rule_b_unreachable`, `test_wa_inbound_kill_switch_drops_sender_line`,
  `test_wa_inbound_operator_reply_processed_once_across_both_entries` (fire both entries' events for one reply),
  `test_wa_inbound_unknown_body_on_sender_line_sends_no_whatsapp_reply` (Hermes loop guard),
  `test_wa_inbound_safe_word_on_sender_line`, `test_wa_diag_menu_on_sender_line_replies_via_sender`.
- **Live:** reply `diag` in the ..7544 chat; the menu arrives in the same chat; reply `1`; the answer arrives. Log shows
  one inbound per reply.

### D4: Fallback trip-wire + display
Expose `whatsapp_sender_entry` (title + id) and `whatsapp_sender_fallbacks` on the existing NM diagnostics/channel-health
attributes. Anomaly to NM (non-WhatsApp channels) when fallbacks occur; reuse the NM channel-health degraded path rather
than a new detector if it already pages.
- **Test:** `test_wa_sender_fallback_counter_and_attribute`.
- **Live:** attribute present, fallbacks = 0 after the live test.

---

## 5. Numbers and knobs

| Knob | Rung | Why | Kill |
|---|---|---|---|
| `nm_whatsapp_sender_entry` | 2 options flow | per-deployment structure, set once | empty = bridge default |
| `NM_WHATSAPP_INBOUND_ENABLED` (existing) | 1 | trust-boundary change needs review | False drops all WA inbound |
| Retry count on `ServiceValidationError` = 1 | 1, named `NM_WHATSAPP_SENDER_RETRY` | bounded, review-gated | 0 = no retry (fallback only by pre-check) |

---

## 6. Volume constraint (..7544 ban history)

..7544 was banned once as a Business account (12-06); now consumer, shared with homelab-notify and Hermes. This cycle
does not change what or how often NM sends, only the line. Gate: **do not set the option live until
PERIMETER-ALERT-STORM-AWAY-1's per-visit dedup has shipped** (card ordering). Pre-switch, read the last 7 days of NM
WhatsApp sends from the NM delivery log (one query) and record the daily count in the README; if it exceeds the
operator's comfort number, raise severity threshold for WhatsApp (existing knob) before switching. Shipping the code with
the option unset is safe at any time.

---

## 7. Portability

Option defaults empty; field hidden when no `wa_bridge` entries (Wigton today). The id is per-install, chosen from the
registry, never a hard-coded id or title. 2.x installs ignore it.

## 8. Non-goals

- Per-person or per-severity sender lines.
- Changing homelab-notify, Hermes, or bridge entry order.
- iMessage self-send (NM-BB-CHATGUID-SELFSEND-1).
- Delivery acks from wa_bridge (known gap, `:3708`).
- Migrating `notify.whatsapp` usage; NM keeps `send_message`.

## 9. Tier

**Tier 2, operator-elevated to three framing-disjoint reviews (Tier 2-DB protocol), no DB triggers.** Send side alone is
Tier 2 (one function, additive, byte-identical when unset). The inbound change widens the command trust boundary on a
path that carries the safe word, which de-escalates security alerts; standing policy (2026-06-08) puts trust-boundary
ripple under three reviews. Framings: A correctness + fallback arithmetic (one send, never zero/two); B lifecycle +
races (entry unload between check and call, options save without reload, listener seeing both entries, Hermes loop);
C adversarial trust boundary (break INV-TRUST and INV-ONCE with concrete event payloads). Plus live validation and README
write-back. One plan review before build (Tier 2 rule).

## 10. Live validation (post-deploy)

1. Option unset: test notification arrives as today (self-chat). Log: no sender lines.
2. Set "WhatsApp 2" (after the dedup gate in section 6). Test notification arrives from ..7544, phone sounds (operator confirms).
3. Reply `diag` then `1` in that chat: menu and answer arrive in the same chat; HA log shows one inbound each.
4. Reply the safe word during a test alert: ack recorded once.
5. Disable the WhatsApp 2 entry briefly (operator-approved, quiet hours excluded): a test notification still arrives
   (self-chat, silent), WARNING logged, `whatsapp_sender_fallbacks` = 1; re-enable; next send from ..7544 again.
