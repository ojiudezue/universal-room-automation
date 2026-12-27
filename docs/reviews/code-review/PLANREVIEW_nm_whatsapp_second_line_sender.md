# PLAN REVIEW — NM-WHATSAPP-SECOND-LINE-SENDER-1

Plan: `docs/planning/PLANNING_nm_whatsapp_second_line_sender.md` (commit 52680789b). Tier 2 plan review (one adversarial
pass) plus framing G (goal fidelity). Reviewer read-only; not HVAC, not presence (neither state-of-play doc applies).

**Verdict: FIX-PLAN** (1 HIGH, 3 MEDIUM, 3 LOW). All fixes are small edits to the plan. The core design (top-level
`config_entry_id`, one edit in `_send_whatsapp`, inbound rule (b) gated on the HA-set entry tag + person match) holds.

## Verified (holds)

| Claim | Evidence |
|---|---|
| `_send_whatsapp` is the only WhatsApp send site | `grep send_message` over the integration: only `notification_manager.py:3764` (WA) and `:3873` (BlueBubbles); `websocket_api.py:241` is the WS connection. `_send_whatsapp(` callers: 3013, 5260, 5448, 6600, 8394 (`_send_reply`), 9433, 10112, 10141, 10784 = 9. `perimeter_alert.py:56` is a comment only. No `notify.whatsapp` use. |
| `send_message` reads top-level `config_entry_id` | live `wa_bridge/__init__.py` `bridge_for` → `_resolve_bridge(hass, call.data.get(ATTR_CONFIG_ENTRY_ID))`; explicit id unknown/unloaded → `ServiceValidationError`; no id → first loaded entry in config order. |
| Inbound entry tag cannot be forged | `_event_data` copies the payload THEN overwrites `config_entry_id`/`instance` with the receiving entry. |
| Reply shape on the second line | Recorder, last 7 days, entry `01M8Q2H4…`: operator messages arrive `from=14258299520@c.us`, `to=2348035437544@c.us`, `fromMe=false`, `config_entry_id=01M8Q2H4…`. Zero `@lid` JIDs in any `whatsapp_message_received` event. Zero `fromMe=true` events on that entry (53 events). |
| INV-ONCE | The main entry's possible fromMe copy has from=main, to=..7544 → fails rule (a) (from≠to) and rule (b) (wrong entry). Also `_is_whatsapp_replay` would drop it if it ever parsed. The bridge emits no fromMe today. PASS. |
| Echo of URA's own alert at the main entry | from=..7544, to=main, entry=main → rule (a) fails, rule (b) wrong entry → `("","")` → dropped before any reply path. "Sorry" cannot fire for it. PASS. |
| Retry/fallback exactly-once | `ServiceValidationError` is raised in `_resolve_bridge` before `bridge.send_message`, so a retry without the key cannot double-send. Echo seed is recorded once before the call; plan says forget only on final failure. PASS as specified. |

## Findings

### HIGH-1 — Hermes shares the ..7544 chat; rule (b) will auto-reply "Sorry, I didn't understand" to the operator's Hermes messages (plan §3 premise is false)
Plan §3: "Today's parser treats unknown tokens as `unknown` replies (counter only); confirm in build…". Wrong: a short
unrecognised body gets `NM_UNKNOWN_REPLY_TEXT` sent back (`notification_manager.py:384-391`; `_log_and_reply` →
`_send_reply` `:8264/:8282` → `_send_whatsapp(..., menu_safe=True)` `:8394`). Only multi-line or >80-char bodies are
suppressed (`NM_UNKNOWN_REPLY_MAX_LEN`).
Measured: in the last 7 days the operator sent 7 messages to ..7544 (that is the Hermes chat; there is only ONE chat
between the operator and ..7544), 6 of them single-line ≤80 chars. After ship with the option set, each of those becomes a
URA inbound and gets "Sorry, I didn't understand…" from URA in the same chat Hermes is answering in, and any short word
that is a URA command (`1/2/3`, `help`, `status`, `diag`, the safe word, describe queries) acts on URA as well as Hermes.
Fix in the plan (decide now, not in build): for rule-(b) messages, unknown bodies are logged with `send=False` (no reply)
regardless of length; state explicitly that URA command words typed to Hermes also reach URA, and get the operator's
acceptance of that (or a prefix rule). Replace the conditional test with
`test_wa_inbound_unknown_short_body_on_sender_line_sends_no_reply` (short, single-line body — the case that replies today).

### MEDIUM-1 — §6 volume gate is already satisfied; the plan would hold the switch for nothing (framing G)
PERIMETER-ALERT-STORM-AWAY-1 is `status: done`, shipped v5.109.13, organic check PASS 12-24 (5 CRITICAL exterior_person
visits in ~14 h, one WhatsApp each, zero repeats) — `kanban.data.yaml:33409`. The plan's "do not set the option live until
… has shipped" reads as pending. Rewrite §6 and §10 step 2: gate met; run the 7-day send-count query, record it in the README,
and **set the option to "WhatsApp 2" at Madrone at deploy** (operator's stated outcome, 12-27). Shipping it empty means the
operator still gets silent alerts after the cycle "ships", which is the exact complaint.

### MEDIUM-2 — options-save path is ambiguous ("confirm the key is on the allowlist")
The key is new, so it is on no allowlist. NM reads `self._config` (`_channel_enabled` `:1744-1756`), a snapshot. If the
builder adds the key to `OPTIONS_RELOAD_SUPPRESS_KEYS` (`__init__.py:6905`, `_NM_C_KEYS` `:7124`) without an
`_apply_in_place` push, the save is persisted but NM keeps the old sender until restart (#53, computed-not-consumed). Pick
one: (a) leave it OFF the allowlist (CM reload on save, same as WhatsApp severity today; memory says CM options save is
1-2 s, safe), or (b) add it AND wire the in-place apply with a test that saves and then sends. Recommend (a).

### MEDIUM-3 — rule (b) should require `fromMe` false and the `to` to be the sender line
Rule (b) as written accepts any non-group event on entry E whose `from` resolves to a person. Today fromMe=0 on that entry,
but homelab-notify, Hermes and URA all send from ..7544; if the bridge ever emits own messages (multi-device sync), any
send where `from` digits match a person would parse. Cheap guard: reject `fromMe is True`; tests for both.

### LOW-1 — `_match_person_by_phone` is fail-open on a short configured phone
`phone.endswith(p_phone[-10:])` (`:7418-7424`) uses the raw configured string. A configured value shorter than 10 digits
(e.g. "7544" or a local number) matches every sender ending in those digits; a formatted value ("+1 (425) 829-9520")
never matches (fail-closed). Rule (b) widens who reaches this matcher from "self" to "anyone messaging ..7544", so
normalise to digits and require ≥10 digits for a rule-(b) match. Add a stranger-suffix test.

### LOW-2 — SelectSelector with value `""` round-trip
An empty-string option value in a dropdown is fragile in the HA frontend. Either use a sentinel (`"default"`) mapped to
"no key", or make the field `vol.Optional` without a default and test the clear path (`test_..._clear_returns_to_default`).

### LOW-3 — Fire-check expectation understates real traffic
§2 "fire check" says rule (b) fired zero times "by construction". True, and the recorder shows 7 operator
messages/week that WILL fire it — use that as the live fire-check expectation instead of only the test-button reply.

## Checks requested

- Knob ladder: sender entry rung 2, retry constant rung 1, kill switches documented. PASS.
- Acceptance criteria discriminate: send-side fallback tests (0 vs 1 vs 2 calls) PASS; inbound Hermes test must use a
  short body (HIGH-1).
- Fallback exactly-once: PASS (SVE is pre-send).
- Portability: field hidden with no `wa_bridge` entries; ids from registry; 2.x ignored. PASS.
- Tier: Tier 2 elevated to 3 reviews is right (trust boundary on the safe-word path). Framing C should explicitly include
  the Hermes shared-chat case from HIGH-1.

## Goal fidelity (G)

Delivers "alerts come from the second number and notify, replies still work, as a setting" — yes, once HIGH-1 is decided
and MEDIUM-1 removes the stale gate. Recommendation: ship with the option **set** to `01M8Q2H4JP1MY1M7TS3CCD771M`
("WhatsApp 2") at Madrone at deploy, recorded in the README; Wigton stays empty (no entries).
