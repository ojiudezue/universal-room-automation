# PLANNING — NM WhatsApp second-line sender (NM-WHATSAPP-SECOND-LINE-SENDER-1)

Card: NM-WHATSAPP-SECOND-LINE-SENDER-1 (approved 2026-12-22; operator 2026-12-27: "I thought we agreed the messages
would start coming from the second number to alert me. Self messages don't page. Should be config.")

Plan review: `docs/reviews/code-review/PLANREVIEW_nm_whatsapp_second_line_sender.md` (FIX-PLAN, 1 HIGH / 3 MEDIUM /
3 LOW). Every finding is resolved in this document; the mapping is in section 11.

**Goal.** URA WhatsApp alerts arrive FROM the "WhatsApp 2" bridge line TO the operator's main number, so the phone
notifies. In that chat URA acts on the safe word only; nothing else typed there is a URA command and URA sends nothing
back to it. The sending line is an options-flow choice by config entry id; unset = today's behaviour. At Madrone it is
set at deploy.

Not HVAC, not presence. Identity model: not applicable (no F1-F5 fact produced or consumed; inbound maps a phone to a
configured NM person, as today).

---

## Operator decisions (2026-12-27, verbatim)

These are also the text for the card's `operator` field.

| Question | Operator answer | Effect in this plan |
|---|---|---|
| "What may URA do in that chat?" | **"Alerts only and safe word only"** | Second-line inbound acts on the safe word only; every other body is ignored silently and counted (D3, INV-TRUST, INV-SILENT) |
| "Turn it on at Madrone when it ships?" | **"On at deploy"** | Option set to `01M8Q2H4JP1MY1M7TS3CCD771M` ("WhatsApp 2") at Madrone during the deploy, through the CM options flow (section 10) |

Card `operator` field text: `2026-12-27: "Alerts only and safe word only" (second-line chat: safe word acks, everything
else ignored silently, counter only). "On at deploy" (set nm_whatsapp_sender_entry = 01M8Q2H4JP1MY1M7TS3CCD771M
"WhatsApp 2" at Madrone via the CM options flow at deploy).`

---

## 0. Institutional context verified

### 0.1 Ground truth re-verified (2026-12-27)

| Fact | Evidence |
|---|---|
| Madrone has two `wa_bridge` entries: `01M6XT2S7DA4BWQ2GVF7SFVQA5` "WhatsApp" (main) and `01M8Q2H4JP1MY1M7TS3CCD771M` "WhatsApp 2" (..7544); neither disabled | `ssh ha` read of `.storage/core.config_entries` |
| wa_bridge 3.6.0. `wa_bridge.send_message` resolves the bridge from **top-level `call.data["config_entry_id"]`** (`bridge_for`, `__init__.py:165-166`). The `data.config_entry_id` form belongs to the `notify.whatsapp` service (`:354`, `:378`), which NM does not use. `config_entry_id` goes at the top level of the `send_message` payload | `/config/custom_components/wa_bridge/__init__.py:165-177` |
| `_resolve_bridge` (`:77-105`): explicit id -> that bridge, else `ServiceValidationError` ("not loaded" / "no such entry") raised before any send; no id -> first loaded entry in config order (= main line today) | same file |
| Inbound event `whatsapp_message_received` is tagged with `config_entry_id` and `instance` by `_event_data` (`:476-481`, fired `:487`), which copies the payload and then overwrites both keys with the receiving entry. A sender cannot forge the tag | same file; plan review "Verified" table |
| Reply shape on the second line (recorder, 7 days): operator messages arrive `from=14258299520@c.us`, `to=2348035437544@c.us`, `fromMe=false`, `config_entry_id=01M8Q2H4…`. 0 `@lid` JIDs; 0 `fromMe=true` of 53 events on that entry | plan review |
| **Hermes shares the ..7544 chat.** There is one chat between the operator and ..7544; the operator sent 7 messages there in 7 days (Hermes traffic), 6 single-line and ≤80 chars | plan review HIGH-1 |
| Today a short unrecognised body is answered with `NM_UNKNOWN_REPLY_TEXT` (`notification_manager.py:384-391`, reply at `:7962`); only multi-line or >`NM_UNKNOWN_REPLY_MAX_LEN` (80, `:384`) bodies are suppressed (`:7947-7948`) | read 2026-12-27 |
| `whatsapp` 2.0.5 (2.x domain) is installed at Madrone with no config entries; it has no `config_entry_id` handling | `ssh ha` grep |
| Wigton: `wa_bridge` 3.6.0 installed, zero `wa_bridge`/`whatsapp` config entries; URA disabled there (memory `project_wigton_not_fully_configured`) | `ssh wigton` read-only |
| Volume gate met: PERIMETER-ALERT-STORM-AWAY-1 `status: done`, shipped v5.109.13, organic PASS 12-24 (5 CRITICAL exterior_person visits in ~14 h, one WhatsApp each, zero repeats) | `kanban.data.yaml:33409` |

### 0.2 Prior-art scan (REUSE-or-BUILD)

Greps run: `grep -rn "_send_whatsapp(\|NM_WHATSAPP_SERVICE_DOMAINS\|wa_bridge\|whatsapp_message_received\|send_message" custom_components/universal_room_automation`;
`grep -n "CONF_NM_WHATSAPP\|CONF_NM_PERSON_WHATSAPP" const.py`; `grep -n CONF_NM_WHATSAPP config_flow.py`;
`grep -n "safe_word\|_match_person_by_phone(\|NM_UNKNOWN_REPLY" notification_manager.py`;
`grep -n "OPTIONS_RELOAD_SUPPRESS_KEYS\|_NM_C_KEYS" __init__.py`. No WhatsApp sender/entry-id key exists anywhere.

| Piece | Verdict | Where |
|---|---|---|
| Single WhatsApp service-call site | REUSE (only send edit point) | `_send_whatsapp`, `notification_manager.py:3696-3781`; the call `:3763-3767`. Only other `send_message` is BlueBubbles `:3873` |
| Domain pick (3.x then 2.x) | REUSE | `NM_WHATSAPP_SERVICE_DOMAINS` `:469`, pick `:3741-3745` |
| Pre-send readiness | REUSE + EXTEND (per-entry) | `_wa_bridge_ready` `:3791-3815` |
| Channel health | REUSE | `_update_channel_health("whatsapp", ...)` `:3754`, `:3768`, `:3778` |
| Echo guard | REUSE unchanged | `_record_outbound_text`, `_forget_outbound_text`, rail 1 `_is_self_echo` at the top of `_process_inbound_reply` (`:7536`) |
| Replay dedup | REUSE unchanged | `_is_whatsapp_replay` `:7302` |
| Inbound handler | EXTEND (second-line branch) | `_handle_whatsapp_reply` `:7279-7299` |
| Inbound parse (self-chat only) | EXTEND (returns which rule matched) | `_parse_whatsapp_event` `:7325-7365` |
| JID -> digits | REUSE | `_wa_jid_digits` `:7320` |
| Phone -> person | REUSE for self-chat; NEW strict variant for the second line | `_match_person_by_phone` `:7420-7426` (raw `endswith(p_phone[-10:])`) |
| Safe-word matcher | REUSE unchanged | `_match_safe_word` `:6723-6743` (strip+lower, ≥4 chars, exact equality with personal word then global `CONF_NM_SAFE_WORD`) |
| Safe-word window form ("duke 2h") | REUSE unchanged | `_NM_SAFEWORD_WINDOW_RE` `:428`, pre-parse `:7598-7652` |
| Safe-word action | REUSE unchanged | `_process_inbound_reply` `:7520`, safe-word branch `:7653`, `:7695-7870` |
| Inbound counters / diagnostics | REUSE dict, NEW key | `_inbound_by_command` `:903`, exposed `:1458` |
| Inbound kill switch | REUSE | `NM_WHATSAPP_INBOUND_ENABLED` `:460` (rung 1) |
| Listener | REUSE | `notification_manager.py:2125-2128` (one listener, sees every entry's events) |
| Options-flow step | REUSE step, NEW field | `async_step_coordinator_notifications`, `config_flow.py:9676`, WhatsApp fields `:9747-9753`; menu key `config_flow.py:1267`, `:1281` |
| Reload-suppression allowlist | NOT USED (key stays off it) | `OPTIONS_RELOAD_SUPPRESS_KEYS` `__init__.py:7720`, `_NM_C_KEYS` `:7126`, listener rules `:6895-6910` |
| `CONF_NM_WHATSAPP_SENDER_ENTRY` | **NEW**, no equivalent in `const.py` (only `_ENABLED` `:5160`, `_SEVERITY` `:5161`, person phone `:5177`) | `const.py` next to `:5161` |
| `NM_WHATSAPP_SENDER_DEFAULT = "default"` sentinel | **NEW** | `const.py` beside the key |
| `NM_WHATSAPP_SENDER_RETRY = 1` | **NEW** | `notification_manager.py` beside `:460` |

Send sites, all through `_send_whatsapp`: `:3013` (main dispatch), `:5260`, `:5448`, `:6600`, `:8394` (`_send_reply`,
`menu_safe=True`), `:9433`, `:10112`, `:10141` (daily summary), `:10784`. Nine callers, re-verified by the plan review.
One edit inside `_send_whatsapp` covers all nine. Builder re-greps `_send_whatsapp(` and `"send_message"` before build;
a new direct call is a plan defect.

Docs and memory consulted: card body (`kanban.data.yaml:33410`); `feedback_alert_latency_over_precision`,
`feedback_registry_not_name_guessing`, `feedback_portability_imperative`, `feedback_parent_entry_reload_watchdog_hazard`
(CM options save measured 1-2 s, no stall), `project_nm_bb_wa_audit_2026_05_30`; cards PERIMETER-ALERT-STORM-AWAY-1,
NM-BB-CHATGUID-SELFSEND-1, NM-DIAG-WHATSAPP-COMPANION-LIVE-CHECK-1. Existing tests:
`quality/tests/test_nm_inbound_whatsapp.py`, `test_nm_whatsapp_truth.py`.

### 0.3 Config-first

No setting does this today: NM's payload has no entry id, so the bridge always picks its first loaded entry (main).
Reordering wa_bridge entries would move homelab-notify and Hermes defaults too and is not durable. Code is required; the
operator asked for a config choice.

---

## 1. Falsifiable invariants

- **INV-SEND.** With the option at the default sentinel (or absent), every `send_message` payload NM emits is
  byte-identical to today (no `config_entry_id` key). With it set to entry E and E loaded, every NM WhatsApp send
  carries `config_entry_id=E`. With it set and E not loaded or absent, the send still goes out via the default entry,
  once, with a WARNING and a counter: never zero sends, never two.
- **INV-TRUST.** On the second line URA acts only on the safe word, only from a configured person, only on the
  configured entry, never fromMe. Precisely: a WhatsApp inbound that is not the self-chat reaches
  `_process_inbound_reply` only if (a) the option is set to E, (b) event `config_entry_id == E`, (c) `fromMe` is not
  true, (d) the `from` digits resolve to a configured NM person under the strict matcher, and (e) the body is the safe
  word for that person (bare, or the window form). The self-chat on the main line keeps its full command set unchanged.
- **INV-SILENT.** Nothing URA sends is a reply to a non-safe-word message on the second line: no command response, no
  `NM_UNKNOWN_REPLY_TEXT`, no menu, no help, no status. Such a message increments one counter and nothing else.
- **INV-ONCE.** One operator reply in the second-line chat is processed at most once (the main entry's possible copy
  is not a second command).

Reviewer C tries to break these with concrete payloads: the operator's short Hermes messages (`status`, `help`, `1`,
`diag`, `thanks`) on entry E; a describe query; the safe word with trailing space or capitals; `duke 5h` above cap;
a fromMe=true event on E whose `from` digits match a person; a stranger whose number ends in a configured short phone;
a family member with a configured phone messaging ..7544; the operator's reply arriving on both entries; option
pointing at a deleted entry; 2.x-only install.

---

## 2. Producer / consumer checks

**Value: sending entry id.** Producer = options field, read from `self._config` and validated at use time with
`hass.config_entries.async_get_entry(id)` and `domain == "wa_bridge"` (registry, never title). Sentinel
`"default"` and empty/absent all mean "no key". Consumers: `_send_whatsapp` payload (trust: decides which line pages),
`_wa_bridge_ready` (gate), second-line inbound branch (trust boundary). Display: NM diagnostics attributes
`whatsapp_sender_entry` and `whatsapp_sender_fallbacks`.

**Value: inbound `config_entry_id`.** Producer = wa_bridge `_event_data` (`:479`), set from the receiving entry; healthy
on 3.6.0. Absent on 2.x events, so the second-line branch never matches there (today's behaviour).

**Value: `fromMe`.** Producer = bridge payload. 0 true events of 53 on E in 7 days; the guard is defensive against
multi-device sync emitting URA's, Hermes's or homelab-notify's own sends from ..7544.

**Fire check.** Today the second-line branch has fired zero times by construction (non-self is dropped). Expected after
ship: the operator's own messages to ..7544 (about 7 a week, nearly all Hermes traffic) each increment
`_inbound_by_command["second_line_ignored"]` and produce no outbound. A safe word typed there produces one ack. That is
the live fire check (section 10), not a test button.

Trip-wire: `whatsapp_sender_fallbacks` > 0 in an hour raises an anomaly through NM's non-WhatsApp channels (Pushover /
iMessage), because a fallback means alerts went silent again. Reuse the NM channel-health degraded path if it already
pages; otherwise one AnomalyDetector entry (builder states which, with file:line).

**Forward trace.** Second-line safe word -> `_process_inbound_reply` -> the existing safe-word branch (ack, authority
check `_is_authorized_to_ack`, window, bulk authority), same as iMessage/Pushover for the same person. Its confirmation
reply goes out via `_send_reply` -> `_send_whatsapp(menu_safe=True)` (`:8394`) and therefore leaves on the second line,
in the same chat. Every other second-line body -> counter, stop.

---

## 3. Inbound rule for the second line

Today: self-chat only (docstring `:7325-7346`). The second line is a dedicated alert number, but Hermes uses the same
chat, so URA must not treat ordinary text there as commands or answer it. Operator: "Alerts only and safe word only".

**Gate order in `_handle_whatsapp_reply` for a second-line event** (the self-chat path is untouched):

1. `NM_WHATSAPP_INBOUND_ENABLED` False -> drop (existing).
2. Group/newsletter/broadcast -> drop (existing).
3. Classify: self-chat (from digits == to digits) -> existing path, full command set. Otherwise second-line candidate
   only if option set to E, `data.get("config_entry_id") == E`, and `data.get("fromMe") is not True`. Anything else ->
   drop (today's behaviour).
4. Replay dedup `_is_whatsapp_replay` (existing).
5. Strict person match (section 3.1). No match -> drop, debug log, no counter beyond the existing "unknown phone" debug.
6. Safe-word test with the existing matcher, no new matching logic:
   - `_match_safe_word(body, person_id)` (`:6723`) true -> pass; or
   - `_NM_SAFEWORD_WINDOW_RE.match(body)` (`:428`) and `_match_safe_word(m.group("word"), person_id)` true -> pass
     (the window form is part of today's safe-word semantics; the duration handling, including the over-cap reply to an
     authorised sender, stays inside `_process_inbound_reply`).
   - Otherwise: `_inbound_by_command["second_line_ignored"] += 1`, debug log (length only, never the body), return. No
     `_process_inbound_reply`, no `_log_and_reply`, no send.
7. Pass -> `_process_inbound_reply(person_id, "whatsapp", body)` unchanged, so the safe word is acked exactly as today,
   including its confirmation reply.

The matcher is exact equality after `strip().lower()` with the person's personal word, else the global word, minimum 4
characters (`:6733-6743`). The pre-check reuses that function verbatim, so the second line can never accept a body the
self-chat would not accept as the safe word. Gating before `_process_inbound_reply` is the chosen design (not a
"second line" flag threaded into it) because it keeps `_process_inbound_reply` byte-identical and makes INV-SILENT a
property of one early return.

**Accepted consequence (operator's choice).** A safe word typed to Hermes in that chat WILL ack URA alerts. Anything
else typed to Hermes reaches URA only as a counter.

### 3.1 Strict phone match for the second line (LOW-1)

New `_match_person_by_phone_strict(digits)`: normalise each configured `CONF_NM_PERSON_WHATSAPP_PHONE` to digits only;
skip a person whose normalised phone has fewer than 10 digits; match when the sender digits end with the last 10
configured digits. Used only by the second-line branch.

The existing `_match_person_by_phone` (`:7420`) has one caller, `_handle_whatsapp_reply` (`:7294`), on the self-chat
path, where sender == bridge owner, so its fail-open on a short configured phone is not reachable by a stranger. It stays
unchanged; changing it would alter the self-chat path the operator wants left alone and could silently stop matching a
formatted configured phone that works today by accident of format. No other callers exist (grep), so there is nothing
else to make trivially safe.

### 3.2 Why this does not widen to strangers

1. The entry tag is set by HA from the receiving bridge, so only messages genuinely delivered to the sender line qualify.
   Messages to the main number still need from == to.
2. A stranger's number does not resolve under the strict matcher -> dropped.
3. WhatsApp `from` is the server-authenticated JID.
4. fromMe events are rejected, so URA's, Hermes's and homelab-notify's own sends from ..7544 can never parse.
5. A configured family member messaging ..7544 can only ack with their own safe word, which they can already do on
   iMessage/Pushover. Nothing else they type there does anything.
6. Kill switches: `NM_WHATSAPP_INBOUND_ENABLED=False` drops all WhatsApp inbound; option at default makes the branch
   unreachable.

### 3.3 INV-ONCE

The operator's reply also exists on the main account as an outgoing message (from=main, to=..7544). If the main entry
emits it, it is fromMe (rejected), from != to (not self-chat) and on the wrong entry -> dropped. NM's own alert, seen by
the main entry as incoming from ..7544, fails the self-chat test and is on the wrong entry -> dropped; echo rail 1 is a
further backstop if it were ever accepted.

---

## 4. Deliverables

### D1: Sender-entry option (rung 2)
`CONF_NM_WHATSAPP_SENDER_ENTRY = "nm_whatsapp_sender_entry"` in `const.py`; `NM_WHATSAPP_SENDER_DEFAULT = "default"`.
Field in `async_step_coordinator_notifications` after WhatsApp severity: `SelectSelector` dropdown whose options are
`{value: "default", label: "Default (first bridge)"}` plus one `{value: entry_id, label: title}` per
`hass.config_entries.async_entries("wa_bridge")`. Default value = current option, else `"default"`. A stored id that no
longer exists is shown as the default sentinel. Label: "WhatsApp sending line" / "Send alerts from this WhatsApp number
so your phone notifies." No wa_bridge entries (Wigton) -> field omitted. Reader treats `"default"`, `""` and absent
identically (no key). Not added to the NM config fingerprint (`:9060-9095`); it does not affect routing.

**Reload behaviour (MEDIUM-2): the key stays OFF `OPTIONS_RELOAD_SUPPRESS_KEYS` (`__init__.py:7720`) and off
`_NM_C_KEYS` (`:7126`).** A changed non-allowlisted key takes the full CM reload path (`__init__.py:6905-6907`), so NM is
rebuilt with the new `self._config` and the next send uses the new line. Adding it to the allowlist without an
`_apply_in_place` push would persist the value while NM kept the old snapshot until restart (Bug Class #53). WhatsApp
severity behaves the same today, and a CM options save is measured at 1-2 s with no stall
(`feedback_parent_entry_reload_watchdog_hazard`). The test pins this.

- **Verify:** dropdown lists "Default (first bridge)" and both Madrone entries by title; stores the entry id or `"default"`.
- **Test:** `test_nm_whatsapp_sender_option_lists_wa_bridge_entries`,
  `test_nm_whatsapp_sender_option_absent_without_entries`,
  `test_nm_whatsapp_sender_option_save_roundtrip` (save E -> options hold E -> form re-renders with E selected),
  `test_nm_whatsapp_sender_option_clear_returns_to_default` (save E, then save `"default"` -> next send payload has no
  `config_entry_id`),
  `test_nm_whatsapp_sender_key_not_reload_suppressed` (key not in `OPTIONS_RELOAD_SUPPRESS_KEYS`; changing it schedules a
  CM reload).
- **Live:** options flow shows "WhatsApp 2"; saved options hold `01M8Q2H4JP1MY1M7TS3CCD771M`; HA log shows the CM entry
  reloaded once on save.

### D2: Send via the chosen entry, with fallback
In `_send_whatsapp`, only when `wa_domain == "wa_bridge"` and the option is a real id:
- If E is a loaded `wa_bridge` entry and its bridge is not in a known-down status, add top-level
  `payload["config_entry_id"] = E`.
- Otherwise omit the key (bridge default sends), WARNING once per state change with reason (`sender_entry_missing` /
  `sender_not_loaded` / `sender_down`), increment `_wa_sender_fallbacks`, mark channel health degraded, still send.
- If the call with E raises `ServiceValidationError` (unloaded between check and call), retry `NM_WHATSAPP_SENDER_RETRY`
  (= 1) times without the key. SVE is raised before any send, so this cannot double-send. Echo seed recorded once before
  the call; forget only on final failure.
- 2.x domain (`whatsapp`): never add the key; INFO once that the option is ignored.

`_wa_bridge_ready` gains an optional `entry_id`: sender usable -> that bridge's status; falling back -> today's
any-bridge logic. A down second line must not fail a send while the main line is up.

- **Verify:** payload has `config_entry_id` only when set and usable; default payload byte-identical to pre-cycle.
- **Test:** `test_wa_send_default_payload_unchanged`, `test_wa_send_sets_config_entry_id`,
  `test_wa_send_falls_back_when_entry_not_loaded`, `test_wa_send_falls_back_when_entry_deleted`,
  `test_wa_send_retries_once_on_service_validation_error`, `test_wa_send_2x_domain_ignores_sender`,
  `test_wa_ready_uses_sender_bridge_status`, `test_wa_ready_main_up_sender_down_still_sends`. The fallback tests assert
  exactly one successful service call AND fallback count 1: a dropped send (0 calls) or double send (2 calls) fails
  differently from a missing warning.
- **Live:** a test notification arrives as a message from ..7544 and the phone sounds; no fallback warning in the log.

### D3: Second-line inbound, safe word only
Extend `_parse_whatsapp_event` to return which rule matched (self-chat or second-line candidate, per section 3 step 3,
including the fromMe rejection). Add the strict matcher (3.1) and the safe-word pre-check plus silent ignore (section 3
steps 5-7) in `_handle_whatsapp_reply`. Update the `_parse_whatsapp_event` docstring and the
`NM_WHATSAPP_INBOUND_ENABLED` comment ("self-chat, or the safe word only from a configured person on the configured
sender line").

- **Verify:** the safe word in the ..7544 chat reaches `_process_inbound_reply(person, "whatsapp", word)` once and is
  acked; `status` in the same chat produces no call to `_process_inbound_reply` and no service call.
- **Test:**
  - `test_wa_inbound_sender_line_safe_word_acks` (bare word, mixed case and surrounding spaces, personal and global)
  - `test_wa_inbound_sender_line_safe_word_window_form_acks` (`duke 2h`)
  - `test_wa_inbound_sender_line_non_safe_word_silent` (parametrised: `1`, `2`, `3`, `help`, `status`, `diag`, `thanks`,
    a describe query, a short single-line unknown body; asserts zero `_process_inbound_reply`, zero service calls,
    `second_line_ignored` incremented per message). The short single-line body is the case that replies today
    (`:7947`), so this test fails on a build that falls through to the unknown path.
  - `test_wa_inbound_sender_line_from_me_rejected` (fromMe=true, `from` digits of a configured person, body = safe word)
  - `test_wa_inbound_sender_line_from_stranger_dropped`
  - `test_wa_inbound_sender_line_short_configured_phone_no_suffix_match` (configured phone "7544"; stranger ending 7544)
  - `test_wa_inbound_sender_line_formatted_configured_phone_matches` ("+1 (425) 829-9520")
  - `test_wa_inbound_main_line_non_self_still_dropped`, `test_wa_inbound_wrong_entry_id_dropped`
  - `test_wa_inbound_sender_unset_branch_unreachable`, `test_wa_inbound_kill_switch_drops_sender_line`
  - `test_wa_inbound_operator_reply_processed_once_across_both_entries`
  - `test_wa_inbound_self_chat_command_set_unchanged` (`1`, `diag`, unknown short body still behave as today on the
    self-chat, including the unknown reply)
- **Live:** section 10 steps 3-4.

### D4: Fallback trip-wire + display
Expose `whatsapp_sender_entry` (title + id) and `whatsapp_sender_fallbacks` on NM diagnostics attributes;
`second_line_ignored` appears through the existing `_inbound_by_command` export (`:1458`). Fallback anomaly per
section 2.
- **Test:** `test_wa_sender_fallback_counter_and_attribute`, `test_wa_second_line_ignored_counter_exported`.
- **Live:** attributes present; fallbacks = 0 after the live test.

---

## 5. Numbers and knobs

| Knob | Rung | Why | Kill |
|---|---|---|---|
| `nm_whatsapp_sender_entry` | 2 options flow | per-deployment structure, set once | `"default"` = bridge default |
| `NM_WHATSAPP_INBOUND_ENABLED` (existing) | 1 | trust-boundary change needs review | False drops all WA inbound |
| `NM_WHATSAPP_SENDER_RETRY` = 1 | 1 | bounded, review-gated | 0 = no retry (pre-check fallback only) |
| Strict-match minimum 10 digits | 1, `NM_WHATSAPP_STRICT_PHONE_MIN_DIGITS` | a shorter number cannot identify a person | none (safety bound) |

---

## 6. Volume (..7544 ban history)

..7544 was banned once as a Business account (12-06); it is now a consumer account shared with homelab-notify and
Hermes. This cycle changes the line, not what or how often NM sends. The dedup gate is met (PERIMETER-ALERT-STORM-AWAY-1
done, v5.109.13, organic PASS 12-24). At deploy, before setting the option, run one query of the last 7 days of NM
WhatsApp sends from the NM delivery log and record the daily count in the README. The option is set at deploy either way
(operator: "On at deploy"); if the count looks high the remedy is the existing WhatsApp severity knob, raised to the
operator as a follow-up, not a hold.

## 7. Portability

Option defaults to the sentinel; field hidden when no `wa_bridge` entries (Wigton). The id is per-install, chosen from
the registry, never a hard-coded id or title in code. 2.x installs ignore it. The Madrone id appears only in the deploy
step and README.

## 8. Non-goals

- Commands other than the safe word on the second line (operator decision).
- Per-person or per-severity sender lines.
- Changing homelab-notify, Hermes, or bridge entry order.
- Changing the self-chat command set or `_match_person_by_phone`.
- iMessage self-send (NM-BB-CHATGUID-SELFSEND-1).
- Delivery acks from wa_bridge (known gap, `:3708`).
- Migrating to `notify.whatsapp`.

## 9. Tier

**Tier 2, operator-elevated to three framing-disjoint reviews (Tier 2-DB protocol), no DB triggers.** The send side alone
is Tier 2 (one function, additive, byte-identical at default). The inbound change opens a new path to the safe word,
which de-escalates security alerts, in a chat shared with another agent; standing policy (2026-06-08) puts
trust-boundary ripple under three reviews. Framings:
- **A** correctness + fallback arithmetic (one send, never zero or two; sentinel/clear round-trip).
- **B** lifecycle + races (entry unload between check and call; options save reloads CM and the next send uses the new
  line; listener seeing both entries).
- **C** adversarial trust boundary, attacking the shared Hermes chat: break INV-TRUST, INV-SILENT and INV-ONCE with
  concrete event payloads (section 1 list), including every short word the operator plausibly types to Hermes, and prove
  no outbound occurs for any of them.

Plus live validation and README write-back. This plan has had its Tier 2 plan review; fixes are in place (section 11).

## 10. Deploy step and live validation

**Set the option at deploy (Madrone)**, via the CM options flow REST API (preferred over writing
`core.config_entries`, which bypasses validation and needs a restart-safe edit):
1. `POST /api/config/config_entries/options/flow` with `{"handler": "<CM entry id>"}` (resolve the CM entry id from the
   registry: domain `universal_room_automation`, entry type coordinator manager).
2. On the menu, `POST /api/config/config_entries/options/flow/<flow_id>` with `{"next_step_id": "coordinator_notifications"}`
   (`config_flow.py:1281`).
3. Submit the `coordinator_notifications` form with every current value unchanged plus
   `nm_whatsapp_sender_entry: "01M8Q2H4JP1MY1M7TS3CCD771M"`; then submit each following NM step
   (`_persons`, `_quiet`, `_cooldowns`, `_volume`, ...) with its pre-filled values unchanged until the flow returns
   `create_entry`. The orchestrator reads each step's schema defaults and echoes them; it does not invent values.
4. Confirm: `core.config_entries` CM options hold the id; HA log shows one CM reload.

**Live validation:**
1. Before setting: test notification arrives as today (self-chat). No sender log lines. Record the 7-day send count.
2. After setting: test notification arrives from ..7544 and the phone sounds (operator confirms). No fallback warning.
3. Fire check on real traffic: the operator's own next messages to ..7544 (Hermes conversation) each increment
   `second_line_ignored`; URA sends nothing back (no NM delivery-log row, no "Sorry, I didn't understand" in the chat);
   HA log shows no `_process_inbound_reply` for them.
4. Safe word typed in the ..7544 chat during a test alert: ack recorded once, confirmation arrives in the same chat.
5. Self-chat on the main line: `diag` still returns the menu there (command set unchanged).
6. Fallback: disable the WhatsApp 2 entry briefly (operator-approved, not during sleep): a test notification still
   arrives (self-chat, silent), WARNING logged, `whatsapp_sender_fallbacks` = 1, anomaly reaches a non-WhatsApp channel;
   re-enable; next send from ..7544 again.

## 11. Plan-review findings resolved

| Finding | Resolution |
|---|---|
| HIGH-1 Hermes shared chat, unknown-reply loop | Operator: "Alerts only and safe word only". Second line acts on the safe word only; all else silent + counter (section 3, INV-SILENT, D3 tests with short bodies) |
| MEDIUM-1 stale volume gate | Gate met; option set at deploy (sections 6, 10) |
| MEDIUM-2 allowlist ambiguity | Key stays off the allowlist; save reloads CM (D1, pinned by test) |
| MEDIUM-3 fromMe | Rejected on the second line (section 3 step 3, test) |
| LOW-1 fail-open matcher | Strict digits-only ≥10 matcher for the second line; existing matcher unchanged, sole caller is the self-chat (3.1) |
| LOW-2 empty-string dropdown value | `"default"` sentinel; save and clear round-trip tests (D1) |
| LOW-3 fire-check expectation | Live fire check uses the operator's own ..7544 messages (section 10 step 3) |
