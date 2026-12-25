# PLANNING: gentle alarm repeats (push only, short schedule, intruder to the summary)

Card: `NM-REPEAT-SCHEDULE-GENTLE-1` (parent `NM-ALERTS-SIMPLICITY-1`, related `NM-MULTI-ALARM-REPEAT-1`).
Tier 3 (section 9). Status: plan, awaiting two plan reviews (completeness + build-prediction) and framing G, then
operator go before build.

`NM:` = `custom_components/universal_room_automation/domain_coordinators/notification_manager.py`; `C:` = `const.py`;
`CF:` = `config_flow.py`; `I:` = `__init__.py`; `db:` = `database.py`. Lines verified on develop `9a3a99f0b`
(2026-12-25). The builder re-greps; every list here is a hypothesis.

## Operator decision (binding, 2026-12-25)

> Slow down. But even the safety stuff is a bit much too. Suggest a better scheme for both ... -> "Yes, but gentler".

Clarified the same day:

- Repeats go to **phone push only**. The first alert, and the repeat at the **last scheduled offset**, also go to
  WhatsApp and iMessage.
- **Smoke, CO, flooding, water leak, freeze, fire**: repeat at **+5, +15, +30 min**, then **every 6 h** until
  acknowledged or Safety verifies the sensors clear.
- **Intruder**: repeat at **+2 and +10 min**, then **no more pushes**; each summary carries a "still unacknowledged"
  line until someone acknowledges.
- Goal: simple enough for "mere mortals with limited attention spans".

## 0. Problem, measured

What the code does today (`NM:5131-5180` `_interval_at_age`; `C:5250`, `C:5330-5333`, `C:5366-5381`):

| Alarm | Today's cadence | Repeats in first 24 h | Channels per repeat |
|---|---|---|---|
| smoke/CO/flood/leak/freeze/fire, schedule `standard` (both houses) | 5 min for 1 h, then 30 min to 24 h, then daily | 12 + 46 = 58 | every routed channel: Pushover, phone push, WhatsApp, iMessage (`NM:5637-5672`, combined `NM:5020-5058`) + speech |
| same, `fast_start` | 60 s for 10 min, then standard | ~66 | same |
| same, `urgent` | 30 s forever | 2,880 | same |
| intruder (and operator extra life-safety tokens) | 30 s forever (`NM:5158-5159`) | 2,880 | same |

**Measure-first probe (read-only, 2026-12-25, `notification_log`, last 30 days):**

| House | Repeat audit rows (`route_reason='repeat'`) by hazard | Channels on each | Life-safety CRITICAL first rows |
|---|---|---|---|
| Madrone | exterior_person 629 (max repeat_20), envoy_write_verification 68, generator 37, blank 11 = 745 | `companion,imessage,pushover,whatsapp` on every row | **0** (no smoke/CO/flood/leak/freeze/fire/intruder CRITICAL ever in the table) |
| Wigton | exterior_person 44 | `companion` | **0** |

All-time life-safety rows at both houses: freeze_risk LOW/MEDIUM/HIGH and water_leak HIGH only. No life-safety
CRITICAL has ever entered the repeat slot at either house. Last repeat row 2026-12-22 20:45: since v5.109.14
(`NM_REPEAT_LIFE_SAFETY_ONLY = True`, `NM:505`, gate `NM:3985`) non-life-safety CRITICALs are sent once and never
repeat.

What this means for the plan:

1. The card's "745 repeat rows" were all non-life-safety and are **already gone** (v5.109.14). This cycle changes a
   path that has fired **zero** times in production. Its value is insurance against the first real (or false) trip;
   its risk is breaking the life-safety path that cannot be observed organically. That shapes section 6: every
   acceptance criterion is in-suite plus one operator-attended drill, and a zero-fire trip-wire already exists
   (`nm.ls_alarm_unrepeated`, `NM:4632`).
2. The worst case the operator worried about (an intruder false trip while away = 2,880 pushes a day on four
   channels) is real by arithmetic, not by history. The fix is still worth it: one false intruder trip would be the
   first one.

## 1. Institutional context verified

### Docs read

| Doc | Read | Relevance |
|---|---|---|
| `docs/planning/PLANNING_nm_multi_alarm_repeat.md` (v5.109.15) | §0-§2 in full, the rest skimmed | Round = one combined message, cadence = fastest of all alarms (`_effective_repeat_interval_s` `NM:5113`), stop-on-clear (§7A), trip-wire (§9), INV-LS-MULTI. This plan changes the cadence the round uses and the channel set it sends to; everything else in it is a constraint |
| `docs/planning/AUDIT_nm_alerts_simplicity.md` | principles §5 A-G, channel tables, §9 split | Principle A "life safety ... repeats until someone acks" stays true (the 6 h tail); principle D "information never pages, goes to the summary" is the intruder tail; principle G "every message must make a sound" (push critical sound stays) |
| `docs/readmes/README_v5.109.15.md` | cadence and round lines | "Cadence = the fastest cadence among all unacked alarms" |
| `docs/Coordinator/NOTIFICATION_MANAGER.md` | §908-914 (via the audit's citation) | documents the select; doc update is a deliverable (D6) |
| HVAC / presence state-of-play | not applicable | NM alert path only, no HVAC or presence value touched |
| `IDENTITY_FUSION_CAMERAS_MANUAL.md` | not applicable | Intruder token comes from Security's entry verdict (`security.py:1864`, `:1883`), no identity fact produced or consumed. F1-F5: none |

Memory bodies consulted: `feedback_marginal_benefit_pushback`, `feedback_no_shadow_mode_day1_correct`,
`feedback_alert_latency_over_precision`, `feedback_page_operator_whatsapp_imessage` (two channels because either bridge
can be down: the reason the escalation offset keeps WhatsApp + iMessage), `feedback_dead_sensor_is_faulty_equipment`,
`feedback_fire_check_and_forward_trace`.

### Greps run and REUSE-or-BUILD per piece

| Grep | Result |
|---|---|
| `NM_REPEAT_\|LIFE_SAFETY_REPEAT\|REPEAT_SCHEDULE\|HOME_CAP` in `*.py` | ladder `C:5330-5333`; home cap/budget `C:5343-5354`; select `C:5366-5381`; consumers `NM:5131-5180` (cadence), `NM:5423-5481` (`_life_safety_repeat_schedule`, `_repeat_phase`), `CF:9961-9994` (select), `I:8681-8690` (re-arm on save) |
| `"priority"` in NM | `_send_pushover` `NM:3466-3471`: CRITICAL = priority **1** + siren. Never priority 2. **Pushover does not repeat on its own** (Pushover's emergency retry needs priority 2 with retry/expire, which URA never sends). No double-repeat to subtract |
| `critical": 1` in NM | `_send_companion` `NM:3544`: `is_critical=True` sends iOS critical sound at volume 1.0 with the safe-word action. Repeats already pass `is_critical=True` (`NM:5646-5650`, combined path). Unchanged |
| `_fire_digest\|_fire_held_summary\|_setup_digest_timers` | `NM:8794`, `NM:8926`, `NM:8707`. Every recipient except a life-safety-only resident gets a morning timer (`NM:8718-8740`, default `NM_HELD_SUMMARY_DEFAULT_TIME = "08:00"`, `NM:482`); digest-pref recipients also get the evening timer. Held summary is **silent when nothing is held** (`NM:8945-8962`) |
| `still unacknowledged\|unacked.*digest` | none: no summary line for unacked alarms exists today |
| `get_unacked_critical_episodes` | `db:5267`, no LIMIT, returns `first_ts`, `last_ts`, newest row fields; `None` on error |
| `_send_(pushover\|companion\|whatsapp\|imessage\|tts)(` between NM:3800-6200 | section 3 |
| `_ls_others_min_interval_s` | `NM:731` init, `NM:4051` slot handover, `NM:4301` reset, `NM:4802` round prepare (built from `last_ts`) |
| `_repeat_phase()` | `NM:1334` diagnostics attribute only (display) |
| `CONF_NM_LIFE_SAFETY_REPEAT_SCHEDULE` in sensor/number/select/switch | none: options-flow only |

| Piece | Verdict |
|---|---|
| Per-alarm schedule shape | **NEW** pure function `_ls_next_due_s(hazard, first_ts, now) -> float \| None` (seconds until next page, `None` = summary-only, no page ever). Replaces the life-safety branch of `_interval_at_age` (`NM:5156-5167`). The non-life-safety ladder below it is **KEEP** (reachable only with `NM_REPEAT_LIFE_SAFETY_ONLY = False`) |
| Offsets / tail values | **NEW** rung-1 constants in `C:` beside the ladder (section 5). Nothing equivalent: the ladder is interval-by-age, not offsets-from-start |
| Which hazards follow which schedule | **REUSED** `NM_SCHEDULED_LIFE_SAFETY_HAZARDS` (`C:5371`) for the smoke schedule; **NEW** `NM_SUMMARY_TAIL_HAZARDS = frozenset({"intruder"})`. Operator extra tokens (`is_life_safety_hazard` extras) follow the **smoke** schedule (fail toward paging) |
| Round cadence (fastest of all alarms) | **REUSED** v5.109.15 hint `_ls_others_min_interval_s` and `_effective_repeat_interval_s` (`NM:5113`): it becomes min over every unacked alarm's `_ls_next_due_s`, skipping `None` |
| Round composer, one combined message | **REUSED** `_ls_round_send_combined` (`NM:4916`); channel set narrowed per round (D3) |
| Channel narrowing | **NEW** one helper `_repeat_channels_for_round(escalate: bool, recipient_cfg) -> set[str]`, applied at every repeat send site (section 3). No existing per-round channel filter |
| Escalation memory | **NEW** `self._ls_escalated_keys: set[key]` (in memory) + boot rule in D3. Considered and rejected: a DB audit row per escalation (an extra write and read on the life-safety path for a once-per-alarm event) |
| Summary line | **REUSED** `get_unacked_critical_episodes` (`db:5267`) + `_ls_label` (`NM:4685` area) inside `_fire_digest` and `_fire_held_summary`; **NEW** formatter `_ls_unacked_summary_lines(person_id)` |
| Intruder after +10 min | **REUSED** the REPEATING state and repeat timer: a "silent round" every `NM_LS_REPEAT_TAIL_S` that sends nothing for summary-only alarms and writes one audit row. **No new state** (section 2 design note) |
| Stop-on-clear, ack, owner fallback, panel lease, trip-wire | **REUSED unchanged** (`NM_LS_STOP_ON_CLEAR` `NM:517`, `_ack_all_criticals_and_release`, `_restore_ls_owner_membership`, `_schedule_panel_delivery`, `_check_ls_unrepeated` `NM:4632`) except the trip-wire exemption in D4 |
| Options-flow select | **RETIRE** (D5) |
| Home cap / budget (`C:5343-5354`, `NM:5182-5270`) | **KEEP + DOCUMENT**: non-life-safety only; life-safety never capped (`NM:5191`). Unreachable while `NM_REPEAT_LIFE_SAFETY_ONLY = True`; stays as the fallback for that kill switch. Not touched |

### Config-first

No setting produces this schedule. The select's three values are all **more** aggressive than what the operator asked
for (the gentlest, `standard`, is 58 repeats on four channels in a day), intruder has no knob at all (30 s forever,
`NM:5158`), and no setting narrows repeat channels: muting WhatsApp/iMessage per person would also mute the first
alert, which the operator wants on all channels. Code is needed.

### Live config (read-only, 2026-12-25, `/config/.storage/core.config_entries`)

| House | `nm_life_safety_repeat_schedule` |
|---|---|
| Madrone | key absent (default `standard`) |
| Wigton | `standard` in the Coordinator Manager options |

## 2. Design

### Schedules

For an unacked life-safety alarm K with episode start `t0` (section "Age anchor"):

- **Smoke schedule** (`NM_SCHEDULED_LIFE_SAFETY_HAZARDS` plus operator extras): pages at `t0 + 300`, `t0 + 900`,
  `t0 + 1800`, then every `21600` s after the last offset, until ack, verified clear (existing stop-on-clear, smoke/CO/
  flooding only; leak and freeze latch until ack as today), or kill.
- **Intruder schedule** (`NM_SUMMARY_TAIL_HAZARDS`): pages at `t0 + 120`, `t0 + 600`, then **summary-only**: no
  push, a line in every summary the recipient gets, until ack.
- **Channels**: the first alert is untouched (all routed channels, `async_notify`). A repeat round sends to phone push
  only. The round that serves K's **last offset** (+30 min smoke, +10 min intruder) also sends WhatsApp and iMessage.
  Tail pages (6 h) are push only.
- **Push fallback, never zero**: a recipient routed for K with no phone push service (or push not routed) gets the
  repeat on Pushover; with neither, on every routed channel (today's behaviour for that person). A recipient is never
  left with no repeat channel because of this cycle.

Pushover is not "push" here. The operator's four channels were "push, Pushover, WhatsApp, iMessage"; repeats keep
only push. Pushover stays on the first alert and as the fallback above. (Open for framing G: if the operator meant
"push-style apps", add Pushover to `NM_REPEAT_CHANNELS`; it is one constant.)

Speech (TTS) repeats and the wall-panel lease: unchanged in shape, but they follow the round times. Speech fires only
on rounds that page someone; a silent round (intruder tail) does not speak. Flag for framing G: the operator said
"push only" about messages; speakers at home are not a message. Default kept: speech on scheduled rounds.

### Round cadence (multi-alarm)

`next_round = min over every unacked life-safety alarm of _ls_next_due_s(K)`, skipping `None`. When every alarm is
summary-only, the next round is a silent round at `NM_LS_REPEAT_TAIL_S`. A round pages (one combined message per
recipient, v5.109.15 composer) only when at least one alarm is due (`age >= offset - NM_REPEAT_DUE_SLACK_S`). Every
alarm still appears in the combined message:

- due alarms as the headline and body (v5.109.15 shape),
- summary-only alarms as a line "Still unacknowledged: Intruder, Front door (since 14:02)", never as the headline.

Example: leak at 0, smoke at 3 min. Rounds at 5 (leak), 8 (smoke), 15, 18, 30 (leak escalates), 33 (smoke escalates),
then 6 h tails. Each round is one push per recipient listing both. Ten pushes in the first 35 min for two alarms,
compared with ~14 today on four channels each.

### Age anchor

Offsets are measured from the alarm's **first** unacked row (`first_ts` from `get_unacked_critical_episodes`), not
the newest. v5.109.15 builds the hint from `last_ts` (`NM:4804`): a hazard that re-raises (new row after cooldown)
would restart its schedule and re-fire +5/+15/+30 forever. Slot: the builder verifies what `created_at` holds after
`_load_ls_slot` and on a fresh `_enter_alerting`, and pins it to the first unacked row of the slot key (test D1-T4).

### Intruder tail: why a silent round and not a new state

The simplest correct shape keeps the state machine untouched: the slot stays REPEATING, the timer keeps running at
the tail interval, and a round where nothing is due sends nothing and writes one pre-acked audit row
(`route_reason="repeat_summary_only"`). Considered and rejected: releasing the slot to IDLE with rows unacked. That
adds a new transition, makes the v5.109.15 trip-wire (`NM:4632`) fire on purpose, changes boot recovery and
slot-promotion rules, and is a rare-fire path on the life-safety state machine. The silent round costs one timer
callback every 6 h.

### Escalation memory and restart

`_ls_escalated_keys` records K once its last-offset round sends WhatsApp/iMessage. Cleared for K when K leaves the
set (ack, clear, kill). After a restart the set is empty; a K whose age is past its last offset and before its first
tail page gets **one** escalation on its next page. Effect: a restart can duplicate one WhatsApp/iMessage per alarm,
never skip one. Duplicating is cheaper than missing (alert latency over precision).

### Summary line

`_ls_unacked_summary_lines(person_id)` reads `get_unacked_critical_episodes()` once, keeps life-safety keys routed to
this person (same router `_route_for_recipient` as the round, so the summary never names an alarm the person was not
paged for), and renders one line per alarm, oldest first:
`Still unacknowledged: Intruder, Front door (since Wed 14:02). Reply with your safe word to clear.`
Included in both `_fire_digest` (top of the message) and `_fire_held_summary`. The held summary **sends** when this
line exists even if nothing is held (today it is silent, `NM:8945`). DB error (`None`): the summary says
"Alarm status unavailable" rather than omitting the section.

**Who has no summary**: life-safety-only residents (`NM:8718-8720`) get no timer. If **no** recipient routed for an
intruder alarm has a summary timer, that alarm falls back to the smoke tail (a push every 6 h). Fail toward paging.

## 3. Falsifiable invariants

**INV-GENTLE-LS (paging never stops early).** While NM is enabled, not suppressed, and `NM_REPEAT_GENTLE_ENABLED` is
True: for every unacknowledged life-safety alarm K that is not Safety-verified clear, in every reachable path
(fresh alert, second alarm, ack of another alarm, slot promotion, stop-on-clear of another alarm, restart, kill and
resume, options save):

- (a) If K is on the smoke schedule, a repeat timer is armed whose fire time is no later than K's next due time
  (`t0 + next offset`, or `t0 + 1800 + n * 21600` in the tail) plus `NM_REPEAT_DUE_SLACK_S`.
- (b) If K is on the intruder schedule and younger than its last offset, (a) holds with its offsets.
- (c) If K is an intruder past its last offset, every summary any routed recipient receives contains K's line, and if
  no routed recipient has a summary timer, (a) holds with the smoke tail.
- (d) Every round that pages K reaches every recipient routed for K on at least one channel (push, else Pushover,
  else all routed channels).

Break it with any reachable state where K is unacked, uncleared, not killed, and either no timer is armed, the armed
fire time is past K's due time + slack, a page round reaches a routed recipient on zero channels, or an intruder past
+10 min appears in no summary and gets no tail push. Section 7 lists the paths reviewer D must try.

**INV-GENTLE-QUIET (no more than the schedule).** With the same preconditions, no repeat round sends WhatsApp or
iMessage except the round serving some K's last offset (or the one post-restart re-escalation), and no repeat round
pages when no alarm is due. Reviewer D breaks it with a reachable extra message.

**Byte-identical kill**: `NM_REPEAT_GENTLE_ENABLED = False` gives today's cadences (`standard` ladder for the smoke
set, 30 s for intruder and extras) and today's channels on every site. The retired select is not resurrected by the
kill switch (it stays `standard`, the value both houses hold).

## 4. Producer and consumer checks

| Value | Producer (how made, health) | Consumers (file:line, trust vs display) |
|---|---|---|
| Next round time | today: `_interval_at_age` (`NM:5141`) via `_effective_repeat_interval_s` (`NM:5113`), hint from `last_ts` (`NM:4802`). After: `_ls_next_due_s` from `first_ts`. Health: `first_ts` is in the DAO today (`db:5267`), never read by NM | `_schedule_repeat` (`NM:5098`, trust: arms the timer); `reschedule_repeat_for_config_change` (`NM:5408`, trust); `_repeat_phase` (`NM:5440`, display, `NM:1334`) |
| Repeat channel set | today: `_gate_channels_for_notify` (`NM:5582`) ∩ `_route_for_recipient` per person. After: that set ∩ `_repeat_channels_for_round` | the four send sites per path (section 3 table) |
| Escalation flag | new `_ls_escalated_keys` | the round composer only |
| Summary-only status | `_ls_next_due_s(...) is None` | round composer (headline vs line), trip-wire exemption (D4), summary formatter, `_repeat_phase` |
| Unacked-alarm summary line | `get_unacked_critical_episodes` (`db:5267`): health good (v5.109.15 live), returns `None` on error | `_fire_digest`, `_fire_held_summary` (trust: the only reminder an intruder gets after +10 min) |
| Select value | options-flow, stored `standard`/absent | `_life_safety_repeat_schedule` (`NM:5423`) → cadence (`NM:5160`) and phase label (`NM:5460`); `I:8681` re-arm. All removed by D5 |

**Fire check.** Life-safety repeat path: 0 fires in 30 days at both houses and 0 life-safety CRITICAL rows ever.
Existing zero-fire coverage: `nm.ls_alarm_unrepeated` (orphan, `NM:4632`) and `nm.ls_alarm_unrouted` (`NM:5601`).
New producer this cycle: the summary line. Its trip-wire is D4's: an intruder past its last offset whose line was not
rendered in any summary within `NM_SUMMARY_LINE_TRIPWIRE_S` (25 h, one morning summary plus slack) fires
`nm.ls_summary_line_missing` (WARNING anomaly + one HIGH notify, the `_ls_fire_anomaly` shape).

**Forward trace.** Intruder page → recipient's phone (critical sound) → safe-word ack action (`NM:3536-3541`) → ack
sweep (security-ack persons only, `_is_authorized_to_ack`). Summary line → recipient reads it → replies safe word on
the summary's channel (WhatsApp/iMessage inbound ack path, unchanged). The summary line therefore must say how to
clear it.

**Policy in the consumer.** Channel narrowing lives in the repeat send sites, not in the router or the gate: the first
alert, all-clears and non-repeat sends keep the router's full set.

## 5. Emission and decision sites (every repeat send)

Every place a repeat round sends, all of which must route through `_repeat_channels_for_round` (Bug Class #53):

| # | Site | Channels today | After |
|---|---|---|---|
| S1 | `_ls_round_send_combined` per-person loop, `NM:5020` Pushover, `:5030` push, `:5041` WhatsApp, `:5051` iMessage | gate ∩ route | ∩ repeat set |
| S2 | `_ls_round_send_combined` owner fallback, `NM:5075` push | push | unchanged (already push only); counts toward (d) |
| S3 | `_repeat_alert` slot-only loop (when `NM_LS_MULTI_ENABLED` False), `NM:5637`, `:5646`, `:5656`, `:5665` | gate ∩ route | ∩ repeat set |
| S4 | `_repeat_alert` owner fallback (multi off), `NM:5683` push | push | unchanged |
| S5 | TTS repeat, `NM:5714` | speech | only on paging rounds (not silent rounds) |
| S6 | panel lease renewal, `NM:5520-5537` (`log_row=False`) | wall panel | every round including silent (display) |
| S7 | All-clear text `_ls_send_text` (`NM:4857`, `:4871-4891`) | channels that woke the person this episode (`round_paged`) | unchanged: still "only those it woke", which now means push plus WhatsApp/iMessage only if the escalation fired |
| S8 | Repeat audit row `NM:5719` | n/a | one row per round including silent rounds (`route_reason` `repeat` or `repeat_summary_only`) |

Decision sites (cadence):

| # | Site | Change |
|---|---|---|
| T1 | `_interval_at_age` life-safety branch `NM:5156-5167` | calls `_ls_next_due_s` when gentle is on |
| T2 | round prepare hint `NM:4802-4808` | min of `_ls_next_due_s` over others from `first_ts`, `None` skipped |
| T3 | slot handover hint `NM:4045-4053` | same function, slot's first row |
| T4 | `_effective_repeat_interval_s` `NM:5113` | `None` everywhere → `NM_LS_REPEAT_TAIL_S` (silent round) |
| T5 | `reschedule_repeat_for_config_change` `NM:5408` and `I:8681` | the select is gone; keep the method (other callers: builder greps), drop the `I:` trigger |
| T6 | `_repeat_phase` `NM:5440` | new labels `ls_offset_<n>`, `ls_tail`, `summary_only` |
| T7 | trip-wire `_check_ls_unrepeated` `NM:4632` | not affected (slot stays REPEATING); the builder confirms a summary-only-only slot never reaches it as an orphan |
| T8 | boot recovery `_recover_state_from_db` / `_load_ls_slot` (`NM:4319`) | first round after boot = min next due, computed from `first_ts`; a past-due offset pages at once (catch-up), never skipped |

## 6. Deliverables

### D1: per-alarm schedule

`_ls_next_due_s(hazard, first_ts, now)` and the constants in section 8. Wire T1-T4, T8.

- **Verify:** smoke alarm unacked: pages at 300, 900, 1800, 1800+21600, 1800+43200 s; no page between.
- **Verify:** intruder: pages at 120 and 600 s; after that the timer fires every 21600 s and sends nothing.
- **Verify:** re-raised hazard (second CRITICAL row of the same key at 20 min) does not restart the schedule (next page
  at 30 min, not 25).
- **Verify (discriminates the anchor):** under the fix the 20-min re-raise pages at 30 min; under the `last_ts` bug it
  pages at 25 min. Different observation, so the test separates them.
- **Test:** `test_nm_gentle_smoke_offsets_then_tail`, `test_nm_gentle_intruder_offsets_then_silent`,
  `test_nm_gentle_reraise_keeps_schedule_first_ts`, `test_nm_gentle_slot_created_at_is_first_row` (D1-T4),
  `test_nm_gentle_restart_catches_up_due_offset`, `test_nm_gentle_kill_switch_byte_identical` (cadence and calls equal
  to a recorded pre-cycle run, per site).
- **Live:** `sensor` attribute `repeat_phase` on the NM diagnostics entity reads `idle` (no alarm) and the options
  flow no longer offers the schedule (D5).

### D2: multi-alarm round under the new cadence

- **Verify:** leak at 0 and smoke at 3 min: round times 5, 8, 15, 18, 30, 33 min, then 6 h tails per alarm; each
  round is one push per recipient listing both.
- **Verify:** intruder (summary-only) + smoke due: the headline is smoke; the intruder appears as a "Still
  unacknowledged" line; no extra round is added for the intruder.
- **Verify:** smoke clears (stop-on-clear) while intruder is summary-only: the slot keeps its silent rounds, the
  all-clear goes to those smoke woke; no intruder push.
- **Test:** `test_nm_gentle_two_alarms_union_of_due_times`, `test_nm_gentle_summary_only_never_headline`,
  `test_nm_gentle_clear_leaves_intruder_silent`, `test_nm_gentle_ack_one_promotes_next_due` (ack of smoke at 10 min
  with a leak at 2 min: next round at the leak's 15 min offset, not later).
- **Live:** in-suite only (zero life-safety CRITICAL in history at both houses); see D7 drill.

### D3: channel narrowing and escalation

`_repeat_channels_for_round` applied at S1 and S3 (S2/S4 already push only).

- **Verify:** a round at +5 min sends push only to a recipient with push, Pushover, WhatsApp and iMessage routed.
- **Verify:** the +30 min smoke round (and the +10 min intruder round) sends push + WhatsApp + iMessage; the +5/+15 and
  tail rounds do not.
- **Verify:** recipient with no push service gets Pushover; with neither, every routed channel.
- **Verify:** restart between +30 min and the first tail: one re-escalation on the next page, then none.
- **Verify (discriminates):** under the fix a +15 min round shows `channel="companion"` on its audit row; under a
  missed site (S3 not narrowed, multi off) it shows `companion,imessage,pushover,whatsapp`.
- **Test:** `test_nm_gentle_repeat_push_only` (parametrised over S1 and S3 with `NM_LS_MULTI_ENABLED` on and off),
  `test_nm_gentle_escalation_at_last_offset_only`, `test_nm_gentle_push_fallback_pushover_then_all`,
  `test_nm_gentle_restart_reescalates_once`, `test_nm_gentle_first_alert_all_channels_unchanged`.
- **Live:** the D7 drill's audit rows (`notification_log.channel`) match the table above.

### D4: summary line and its trip-wire

- **Verify:** an intruder past +10 min appears in the next morning summary of every routed recipient with a summary
  timer, digest-pref and immediate-pref alike; the held summary sends when this is its only content.
- **Verify:** after ack, the line is gone from the next summary.
- **Verify:** an intruder whose routed recipients are all life-safety-only gets 6 h tail pushes instead.
- **Verify:** DB error → "Alarm status unavailable" line, summary still sent.
- **Verify:** trip-wire `nm.ls_summary_line_missing` fires when a summary-only alarm has gone
  `NM_SUMMARY_LINE_TRIPWIRE_S` without a rendered line; does not fire when it was rendered.
- **Test:** `test_nm_gentle_summary_line_digest_and_held`, `test_nm_gentle_held_summary_sends_for_line_only`,
  `test_nm_gentle_summary_line_cleared_on_ack`, `test_nm_gentle_no_summary_recipient_falls_back_to_tail`,
  `test_nm_gentle_summary_line_db_error`, `test_nm_gentle_summary_line_tripwire`.
- **Live:** next Madrone 08:00 summary after deploy carries no "Still unacknowledged" section (none unacked) and still
  sends exactly as before (discriminates against a formatter that breaks the empty case).

### D5: retire the schedule select

- Remove the select from the Coordinator Manager quiet step (`CF:9955-10000`), the `I:8681-8690` re-arm, the
  `_life_safety_repeat_schedule` reader and its two consumers (`NM:5160`, `NM:5460`). Keep
  `CONF_NM_LIFE_SAFETY_REPEAT_SCHEDULE` and the three value constants in `C:` with a "retired 2026-12, stored values
  are ignored" comment (KEEP + DOCUMENT): removing the key name would make any stored value an unknown key in
  options-flow code that iterates stored options.
- **Stored values**: Madrone has no key; Wigton has `standard`. Both are left in place and ignored. No migration: a
  migration that rewrites `core.config_entries` for a now-ignored value is risk with no effect. An install that had
  chosen `urgent` (none known) loses 30 s paging silently; recorded here as accepted.
- Strings: remove the select's label from `strings.json` / `translations/en.json`.
- **Verify:** options flow quiet step renders without the select; saving the step does not drop or rewrite Wigton's
  stored `standard`.
- **Test:** `test_cm_quiet_step_no_schedule_select`, `test_nm_ignores_stored_schedule_value` (stored `urgent` gives
  the gentle schedule).
- **Live:** open the Coordinator Manager options at both houses (read-only view); select absent; `ssh wigton` grep
  shows the stored key unchanged.

### D6: docs

`docs/Coordinator/NOTIFICATION_MANAGER.md` repeat section, the `AUDIT_nm_alerts_simplicity.md` principle A line
("repeats until someone acks" → the schedule), the card's README.

### D7: operator-attended drill (live acceptance for the life-safety path)

At the deploy checkpoint, with the operator present and awake (no restart or drill while the house sleeps): raise a
test smoke CRITICAL at Madrone through the existing safety path the builder identifies (no new test hook unless none
exists; if none exists, say so and keep the path in-suite only). Watch: first alert on all channels; push at +5 and
+15; push + WhatsApp + iMessage at +30; ack with the safe word; all-clear to those woken. Evidence: `notification_log`
audit rows `repeat_1..3` with their `channel` values. If the operator declines the drill, the life-safety path is
recorded as in-suite only in the README, as v5.109.15 did.

## 7. What reviewer D should try (paths for INV-GENTLE-LS)

Second alarm during the first's offsets; ack of the slot alarm with others unacked (promotion picks the soonest due,
not the newest); stop-on-clear of the slot while an intruder is summary-only; kill then resume across an offset
boundary; restart at +29 min (catch-up at boot must page at +30, not +6 h); restart past +30 min (no skip of the
first tail); `NM_LS_MULTI_ENABLED = False` (S3 path); a recipient with only WhatsApp; an intruder routed only to a
life-safety-only resident; a summary that errors; options save (D5 removed the re-arm: is there any other config key
whose save cancels the repeat timer?); `async_call_later` firing early by under a second (slack); `first_ts` missing
or unparseable (`_age_s` returns 0, so the alarm looks brand new: the next page is +5 min, acceptable, never
"no page"); intruder plus `NM_REPEAT_LIFE_SAFETY_ONLY = False` (non-life-safety slot path unaffected).

## 8. Knobs

All rung 1 (module constants in `C:` beside the ladder): life-safety paging cadence is a reviewed safety contract
(precedent `C:5248-5249`), and the operator asked for fewer settings, not more.

| Knob | Value | Why | Kill / edge semantics |
|---|---|---|---|
| `NM_REPEAT_GENTLE_ENABLED` | `True` | master switch for this cycle | `False` = pre-cycle cadence and channels, byte-identical (select stays retired, reads as `standard`) |
| `NM_LS_REPEAT_OFFSETS_S` | `(300, 900, 1800)` | operator's +5/+15/+30 | must be non-empty and ascending (import-time assert); last entry is the escalation offset |
| `NM_LS_REPEAT_TAIL_S` | `21600` | every 6 h | must be > 0 (assert): life-safety tail can never be switched off by a constant |
| `NM_INTRUDER_REPEAT_OFFSETS_S` | `(120, 600)` | operator's +2/+10 | non-empty, ascending; last entry is the escalation offset |
| `NM_SUMMARY_TAIL_HAZARDS` | `frozenset({"intruder"})` | which tokens go summary-only after their offsets | empty = every life-safety token on the smoke schedule |
| `NM_REPEAT_CHANNELS` | `("companion",)` | push only | fallback order `NM_REPEAT_FALLBACK_CHANNELS = ("pushover",)` then all routed |
| `NM_REPEAT_ESCALATION_CHANNELS` | `("whatsapp", "imessage")` | two bridges, either can be down | empty = no escalation |
| `NM_REPEAT_DUE_SLACK_S` | `5` | timer jitter | 0 = exact |
| `NM_SUMMARY_LINE_TRIPWIRE_S` | `90000` (25 h) | one daily summary plus slack | 0 disables the trip-wire only |

Retired: `CONF_NM_LIFE_SAFETY_REPEAT_SCHEDULE` and its select (rung 2). Kept unchanged: `NM_REPEAT_PHASE1_S`,
`NM_REPEAT_PHASE1_WINDOW_S`, `NM_REPEAT_PHASE2_S`, `NM_REPEAT_DAILY_AFTER_S` (non-life-safety ladder, reachable only
with `NM_REPEAT_LIFE_SAFETY_ONLY = False`, and the gentle kill path), `NM_REPEAT_INTERVAL_LIFE_SAFETY` (kill path and
the S1 test oracle), `NM_REPEAT_FAST_START_S` / `_WINDOW_S` (KEEP + DOCUMENT: unreachable once the select is
retired; comment "retired with the select"), home cap and budget.

## 9. Non-goals

- First-alert channels, severity routing, quiet hours, mutes, DND: unchanged.
- Non-life-safety CRITICALs: still sent once (v5.109.14).
- Stop-on-clear rules, which hazards clear (smoke/CO/flooding only), the dead-sensor rule, ack authority, owner
  fallback, all-clear wording: unchanged.
- Pushover priority 2 emergency retry: not adopted (it would add a second repeat engine outside URA's control).
- A per-person or UI schedule choice: not offered (simplicity; the select is being removed, not replaced).
- Perimeter / exterior_person: not life safety, not touched.
- Changing what Security raises as intruder, or its severity.
- A new test-alarm button (D7 uses an existing path or stays in-suite).

## 10. Tier

**Tier 3.** Triggers: the change threads a value (next due time, channel set) through the life-safety repeat state
machine with several send sites (Bug Class #53 risk, section 5); a wrong path is a safety failure (an alarm that
stops paging); the area has a fresh history of multi-review cycles (v5.109.14, v5.109.15). Build by
`ura-super-builder`. Reviews: A local correctness (schedule arithmetic, fallback), B state-machine integrity
(promotion, restart, kill/resume, timers), C per-site source mutation over S1, S3, T1-T4, T8 and the summary
formatter, D adversarial completeness on INV-GENTLE-LS and INV-GENTLE-QUIET, plus framing G (does it deliver
"gentler, push only, intruder to the summary" without leaving an alarm unpaged). Operator checkpoint before deploy.
Two plan reviews before build (completeness, build-prediction).

## 11. Open questions for framing G / the operator

1. Pushover: treated as not-push (repeats skip it unless the person has no phone push). One constant flips it.
2. Speakers: speech repeats at the scheduled rounds (not every 5 min any more). Keep, or drop speech from repeats?
3. Operator extra life-safety tokens follow the smoke schedule (fail toward paging). Confirm.
