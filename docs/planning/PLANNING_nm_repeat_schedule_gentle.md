# PLANNING: gentle alarm repeats (push only, short schedule, intruder to the summary)

Card: `NM-REPEAT-SCHEDULE-GENTLE-1` (parent `NM-ALERTS-SIMPLICITY-1`, related `NM-MULTI-ALARM-REPEAT-1`). Tier 3
(section 10). Revision 2 (2026-12-25): rewritten after the completeness review and the build-prediction + goal-fidelity
review (both FIX-IN-PLAN). Section 12 maps every finding to where it is resolved. Next: operator answers to §11, then
build by `ura-super-builder`.

`NM:` = `custom_components/universal_room_automation/domain_coordinators/notification_manager.py`; `C:` = `const.py`;
`CF:` = `config_flow.py`; `I:` = `__init__.py`; `db:` = `database.py`; `S:` = `domain_coordinators/safety.py`. Lines
verified on develop `9a3a99f0b` / `8cc743e32` (identical NM). The builder re-greps; every list here is a hypothesis.

## Operator decision (binding, 2026-12-25)

> Slow down. But even the safety stuff is a bit much too. Suggest a better scheme for both ... -> "Yes, but gentler".

- Repeats go to **phone push only**. The first alert, and the repeat at the **last scheduled offset**, also go to
  WhatsApp and iMessage.
- **Smoke, CO, flooding, water leak, freeze, fire**: repeat at **+5, +15, +30 min**, then **every 6 h** until
  acknowledged or Safety verifies the sensors clear.
- **Intruder**: repeat at **+2 and +10 min**, then **no more pushes**; each summary carries a "still unacknowledged"
  line until someone acknowledges.
- Goal: simple enough for "mere mortals with limited attention spans".

## 0. Problem, measured

Today (`NM:5131-5180` `_interval_at_age`; `C:5250`, `C:5330-5333`, `C:5366-5381`):

| Alarm | Today's cadence | Repeats in first 24 h | Channels per repeat |
|---|---|---|---|
| smoke/CO/flood/leak/freeze/fire, schedule `standard` (both houses) | 5 min for 1 h, 30 min to 24 h, then daily | 58 | every routed channel (Pushover, push, WhatsApp, iMessage) + speech |
| same, `fast_start` | 60 s for 10 min, then standard | ~66 | same |
| same, `urgent` | 30 s forever | 2,880 | same |
| intruder and operator extra life-safety tokens | 30 s forever (`NM:5158-5159`) | 2,880 | same |

Measure-first probe (read-only, 2026-12-25, `notification_log`, last 30 days):

| House | Repeat audit rows by hazard | Channels | Life-safety CRITICAL rows ever |
|---|---|---|---|
| Madrone | exterior_person 629, envoy_write_verification 68, generator 37, blank 11 = 745 | `companion,imessage,pushover,whatsapp` on every row | **0** |
| Wigton | exterior_person 44 | `companion` | **0** |

The card's 745 rows were all non-life-safety and stopped with v5.109.14 (`NM_REPEAT_LIFE_SAFETY_ONLY = True`, `NM:505`,
gate `NM:3985`; last row 2026-12-22 20:45). This cycle changes a path that has never fired at either house. Its value
is insurance against the first real or false trip (one false intruder trip while away = 2,880 pushes a day on four
channels today). Consequence: the life-safety path is proven in-suite plus one operator-attended drill (D8), and every
new producer gets a zero-fire trip-wire.

## 1. Institutional context verified

### Docs read

| Doc | Relevance |
|---|---|
| `PLANNING_nm_multi_alarm_repeat.md` (v5.109.15), §0-§2 in full, parked list (:225-234), accepted limit (:800-810) | Round = one combined message; cadence = fastest of all alarms; stop-on-clear; trip-wires; INV-LS-MULTI. Two revival triggers fire here (section 2.9) |
| `AUDIT_nm_alerts_simplicity.md` | Principle A (life safety repeats until ack: the 6 h tail keeps it), D (information goes to the summary: the intruder tail), G (every message makes a sound) |
| `README_v5.109.15.md` | "Cadence = the fastest cadence among all unacked alarms" |
| `docs/Coordinator/NOTIFICATION_MANAGER.md` §908-914 | documents the select; updated by D9 |
| Both plan reviews of revision 1 (scratchpad `review_plan_repeat_completeness.md`, `review_plan_repeat_buildpredict.md`) | section 12 |
| HVAC / presence state-of-play | not applicable: NM alert path only |
| `IDENTITY_FUSION_CAMERAS_MANUAL.md` | not applicable: intruder comes from Security's entry verdict (`security.py:1864`, `:1883`); no F1-F5 fact produced or consumed |

Memory bodies: `feedback_marginal_benefit_pushback`, `feedback_no_shadow_mode_day1_correct`,
`feedback_alert_latency_over_precision`, `feedback_page_operator_whatsapp_imessage` (two bridges because either can be
down: why escalation keeps both), `feedback_dead_sensor_is_faulty_equipment`, `feedback_fire_check_and_forward_trace`,
`feedback_parent_entry_reload_watchdog_hazard` (D6).

### Greps run

| Grep | Result |
|---|---|
| `NM_REPEAT_\|LIFE_SAFETY_REPEAT\|REPEAT_SCHEDULE\|HOME_CAP` | ladder `C:5330-5333`; home cap/budget `C:5343-5354`; select `C:5366-5381`; consumers `NM:5131-5180`, `NM:5423-5481`, `CF:9961-10001`, `I:7120`, `I:7134` (`_NM_C_KEYS`), `I:8681-8690`; strings `strings.json` / `translations/en.json` :1820, :1829, :2898-2902 |
| `CONF_NM_LIFE_SAFETY_REPEAT_SCHEDULE` in tests | nine files: `test_cm_reload_suppression`, `test_reload_watchdog_hazard`, `test_room_options_reload_suppression`, `test_safety_nm_refire`, `test_part2_ec_hc_writeback`, `test_nm_multi_alarm`, `test_notification_hygiene`, `test_nm_cycle_b_safety_rails`, `test_nm_life_safety_slot_precedence` |
| `reschedule_repeat_for_config_change` callers | one: `I:8685` |
| `NM_CRITICAL_REPEAT_INTERVAL` | defined `C:5239`, imported `NM:115`, no use |
| `"priority"` in NM | `_send_pushover` `NM:3466-3471`: CRITICAL = priority **1** + siren, never 2. **Pushover does not repeat on its own** |
| `critical": 1` | `_send_companion` `NM:3544`: iOS critical sound, volume 1.0, safe-word action. Repeats pass `is_critical=True`. Unchanged |
| digest / summary | `_setup_digest_timers` `NM:8707` (every non-life-safety-only person gets a morning timer, default 08:00 `NM:482`; unparseable time warns and skips, `NM:8742`); `_fire_digest` `NM:8794` routes non-digest-pref people to `_fire_held_summary` (`NM:8810-8820`), which returns early when nothing is held (`NM:8943-8962`) |
| `still unacknowledged` | none |
| `get_unacked_critical_episodes` | `db:5267`: no LIMIT, `first_ts`, `last_ts`, newest row fields, excludes `[audit]` and dry-run rows, `None` on error |
| anchor sites (`created_at` / `last_ts` / `timestamp` used as alarm age) | `NM:4074-4087` (`_enter_alerting` stamps now), `NM:4350-4351` (`_load_ls_slot` from `last_ts`), `NM:9514` (single-slot recovery from newest row), `NM:4947` (composer "created" for others), `NM:4810` (snapshot age), `NM:4048` (handover hint reads `_old["created_at"]`), `NM:4802-4808` (round hint from `last_ts`) |
| panel lease | `NM_PANEL_LEASE_TTL_MIN_DEFAULT = 30`, max 240 (`C:5298-5300`); renewed only by repeat rounds (`NM:5511-5537`, comment `NM:9627`) |
| `_ls_unrouted_keys` | built `NM:5093`, fires `nm.ls_alarm_unrouted` anomaly + HIGH notify `NM:5601-5611`, throttle `NM_LS_ORPHAN_RENOTIFY_S = 3600` (`NM:526`) |
| `_ls_paged_this_boot` | `NM:742`; overwritten per round `NM:5089-5090`; cleared `NM:2174`, `NM:4382-4387` |
| post-ack re-fire | `_re_evaluate_hazard` `NM:6130-6164`: after ack + cooldown (smoke/CO 2 min, intrusion 3 min, `C:5220-5224`) a still-active hazard calls `async_notify` CRITICAL (full first alert, all channels, new episode). Intruder included via `SECURITY_REFIRE_HAZARD_TYPES` (`security.py:108`) |
| recovery age bound | `NM_RECOVERY_MAX_AGE_H = 24.0` (`NM:430`), applied on the single-slot path `NM:9450-9473`; the multi path drops only on a verified clear (`NM:9322-9333`); fallback to single-slot when multi is off or derive returns `None` (`NM:9309-9315`) |

### REUSE-or-BUILD per piece

| Piece | Verdict |
|---|---|
| Schedule function | **NEW** `_ls_due_at(key_state) -> datetime \| None`: absolute time of the next page for one alarm, from its start and its served offset (section 2.2). `None` = summary-only |
| Per-alarm progress | **NEW** in-memory cache `_ls_progress[key] = (first_ts, served_index, last_served_at)`, rebuilt from DB at boot/resume (section 2.3). DB is the truth |
| Progress read | **NEW** DAO `get_ls_repeat_progress()` in `db:`: newest pre-acked `route_reason='repeat'` audit row per key since that key's `first_ts`. Nothing equivalent exists |
| Offsets / tail / channels | **NEW** rung-1 constants in `C:` beside the ladder (section 8) |
| Hazard grouping | **REUSED** `NM_SCHEDULED_LIFE_SAFETY_HAZARDS` (`C:5371`) for the smoke schedule; **NEW** `NM_SUMMARY_TAIL_HAZARDS = frozenset({"intruder"})`; operator extra tokens follow the smoke schedule |
| Round cadence | **REUSED** v5.109.15 "fastest of all" in `_effective_repeat_interval_s` (`NM:5113`), changed from relative seconds to the soonest absolute due time |
| Round composer | **REUSED** `_ls_round_send_combined` (`NM:4916`) with a per-recipient due filter and narrowed channels |
| Channel narrowing | **NEW** helper `_repeat_channels(recipient_cfg, routed, escalate) -> set[str]` |
| Panel lease renewal | **NEW** renew-only timer `_ls_panel_renew_unsub` (section 2.7); **REUSED** `_schedule_panel_delivery(log_row=False)` |
| Summary line | **REUSED** `get_unacked_critical_episodes`, `_ls_label`, `_route_for_recipient`; **NEW** `_ls_unacked_summary_lines(person_id)` and the recorded set `_summary_timer_ids` |
| Intruder tail | **REUSED** REPEATING state + repeat timer: silent rounds, no new state (section 2.6) |
| Stop-on-clear, ack authority, owner fallback, orphan trip-wire | **REUSED unchanged** except the exemptions in 2.6 |
| Schedule select | **RETIRE** from the UI and reader; key kept in `_NM_C_KEYS` (D6) |
| Home cap / budget, non-life-safety ladder | **KEEP + DOCUMENT**: unreachable while `NM_REPEAT_LIFE_SAFETY_ONLY = True` |
| `NM_CRITICAL_REPEAT_INTERVAL` | **KEEP + DOCUMENT**: unused legacy constant; comment "unused, retained for old source-anchored tests"; not deleted in this cycle |

### Config-first

No setting produces this schedule. All three select values are louder than what was asked, intruder has no knob (30 s
forever), and no setting narrows repeat channels without also muting the first alert. Code is needed.

### Live config (read-only, `/config/.storage/core.config_entries`)

| House | `nm_life_safety_repeat_schedule` |
|---|---|
| Madrone | absent (default `standard`) |
| Wigton | `standard` (Coordinator Manager options) |

## 2. Design

### 2.1 Schedules

For an unacknowledged life-safety alarm K with start `t0` (2.4):

- **Smoke schedule** (`NM_SCHEDULED_LIFE_SAFETY_HAZARDS` plus operator extras): offsets 300, 900, 1800 s; then tail
  pages at `t0 + 1800 + n * 21600` (n = 1, 2, ...). Ends at ack, verified clear (smoke/CO/flooding only; leak and freeze
  latch until ack, unchanged), or kill.
- **Intruder schedule** (`NM_SUMMARY_TAIL_HAZARDS`): offsets 120, 600 s; then summary-only. If no recipient routed for K
  has a summary timer (2.8), K uses a tail at `t0 + 600 + n * 21600` instead (fail toward paging).

### 2.2 Due times and served offsets

Each alarm has a **served index** `i` (−1 = nothing served yet; 0..len−1 = offset served; len.. = tail pages served).
The next due time is a function of `t0` and `i` only, never of "now" or the round time:

- next offset `offsets[i+1]` if `i + 1 < len(offsets)`: due at `t0 + offsets[i+1]`;
- else tail page `m = i + 1 − len(offsets) + 1`: due at `t0 + offsets[-1] + m * NM_LS_REPEAT_TAIL_S`;
- intruder with a summary recipient and `i >= len(offsets) − 1`: `None`.

A round at time `now` treats K as **due** when `now >= due_at(K) − NM_REPEAT_DUE_SLACK_S`. Serving K sets `i` to the
**highest** index whose due time is `<= now + slack`. So:

- a timer that fires up to 5 s early serves the offset once and moves on (no second page for the same offset);
- missed offsets (restart, kill) collapse into **one** page at the highest missed index;
- the tail is counted from `t0 + last offset`, never from the round time, so it does not drift.

### 2.3 Progress state and restart

`_ls_progress[key] = (first_ts, i, last_served_at)` is an in-memory cache. Its truth is the DB: every paging round
writes one pre-acked audit row **per key it served** (`message="[audit]"`, `acknowledged=1`, `severity="CRITICAL"`,
`route_reason="repeat"`, `matrix_branch=f"ls_idx_{i}"`, the key's own coordinator/hazard/location, `channel` = channels
sent for that key). Today's single round row (`NM:5719`) becomes one row per served key. At boot and on resume,
`get_ls_repeat_progress()` rebuilds `i` per key from the newest such row with `timestamp >= first_ts`; no row = `i = −1`.
A cache entry whose stored `first_ts` differs from the DB `first_ts` (a new episode after ack) is discarded.

Consequence: a restart at +7 min (offset +5 served) does not re-page; a restart at +49 min with +30 unserved pages once
at boot, with escalation. No "re-escalate after restart" duplicate exists.

Sync points (the parked-backlog concern, 2.9): preempt keeps entries (key persists); ack and verified clear pop K; kill
and registry cancel clear the cache; boot, resume and promotion rebuild from DB. A stale entry can only be wrong in one
direction and is caught by the `first_ts` check.

### 2.4 Anchor: first row, everywhere

`t0` = the key's first unacknowledged row (`first_ts`). Every site that sets or reads an alarm's age switches to it:

| Site | Today | After |
|---|---|---|
| `NM:4074-4087` `_enter_alerting` | `created_at = now` | if the incoming CRITICAL's key equals the slot key and the slot is ALERTING/REPEATING, keep the slot's `created_at` (same episode); else `now` (it is the first row) |
| `NM:4350-4351` `_load_ls_slot` | `last_ts` | `first_ts` |
| `NM:9514` single-slot recovery | newest row `timestamp` | the slot key's `first_ts` via `get_unacked_critical_episodes` (fallback: oldest unacked row of the key) |
| `NM:4802-4808` round hint | `last_ts`, relative seconds | absolute `due_at` from `first_ts` and progress |
| `NM:4048` handover hint | `_old["created_at"]`, relative | absolute `due_at` of the old slot |
| `NM:4947` composer "created" | `last_ts` | `first_ts` ("since 14:02" shows the start) |
| `NM:4810` snapshot `age_s` | `last_ts` | `first_ts` (display) |

A same-key re-raise while unacked keeps the original start. A re-raise after an ack is a new episode (2.10).

### 2.5 Round cadence and per-recipient rules

- `_ls_next_due_at` = the soonest `due_at` over every unacked life-safety alarm (slot + others), `None` skipped. Stored
  as an **absolute** time. `_schedule_repeat` converts it to a delay once, at arm time:
  `max(1, (next_due_at − utcnow()).total_seconds())`. When every alarm is `None`, the next round is a silent round at
  `now + NM_LS_REPEAT_TAIL_S`.
- **Per-recipient due filter.** In a round, recipient P is sent a message only if at least one alarm **routed to P** is
  due. P's message headlines P's newest due routed alarm and lists P's other routed alarms (due, not due, or
  summary-only) as lines: "Also unacknowledged: Leak, Laundry (since 14:05)". A P with nothing due gets nothing.
- **Escalation per recipient.** P gets WhatsApp + iMessage in a round iff at least one alarm routed to P is served at
  its last offset in this round. Once per recipient per round, however many alarms escalate in it. One escalation per
  alarm ever (2.3). Example: leak at 0 and smoke at 3 min, both routed to P: rounds at 5, 8, 15, 18, 30 (leak
  escalates: push + WhatsApp + iMessage), 33 (smoke escalates: again), then tails. Two escalations three minutes apart
  are intended: each alarm is told once on every channel.
- A summary-only alarm is never a headline and never makes a round happen.

### 2.6 Intruder tail: silent rounds

The slot stays REPEATING; the timer keeps running. A round where no alarm is due for anyone sends nothing, speaks
nothing, and writes one pre-acked audit row (`message="[audit]"`, `acknowledged=1`, `route_reason="repeat_summary_only"`).
`get_unacked_critical_episodes` already excludes `[audit]` and acked rows, so silent rows never become episodes, never
move `last_ts`/`first_ts`, and never feed the orphan trip-wire. Rejected: releasing the slot to IDLE with rows unacked
(new transition on the life-safety state machine, deliberate trip-wire firing, recovery and promotion changes).

Silent and not-due handling in the existing trip-wires:

- `nm.ls_alarm_unrouted` (`NM:5093`, `NM:5601-5611`): an alarm counts as routed for the round when it is summary-only
  or not due this round. Only an alarm that is due and reached no recipient is unrouted. So silent rounds and not-due
  rounds never send "Life-safety alarm reaches nobody".
- `nm.ls_alarm_unrepeated` (`NM:4632`): unaffected (slot stays REPEATING).
- Anomaly text `NM:4558` "This alarm will repeat until someone acknowledges it" becomes "This alarm stays open until
  someone acknowledges it".

### 2.7 Panel display lease

Paging and display are split. While any life-safety alarm is unacked, a renew-only timer re-runs
`_schedule_panel_delivery(log_row=False)` for every unacked alarm every `ttl/2` (ttl = the live panel lease TTL knob,
default 30 min, max 240). Started when a slot loads, cancelled at release, kill and teardown. Repeat rounds still renew
too (unchanged). This removes the gap where the panel would stop showing an alarm between +60 min and the 6 h tail.

### 2.8 Summary line

- `_summary_timer_ids`: set of person ids that actually got a summary timer, recorded inside `_setup_digest_timers`
  when `async_track_time_change` is armed (so a bad time string, which warns and skips, does not count). "K has a
  summary recipient" = some person routed for K is in this set. No second copy of the rule.
- `_ls_unacked_summary_lines(person_id)`: one read of `get_unacked_critical_episodes()`, life-safety keys routed to this
  person (`_route_for_recipient`), oldest first:
  `Still unacknowledged: Intruder, Front door (since Wed 14:02). Acknowledge from the alarm notification on your phone, or reply with your safe word.`
  (Both ways work: the push carries the safe-word action `NM:3536-3541`; WhatsApp/iMessage summaries accept a safe-word
  reply via the inbound ack path.) DB error (`None`): "Alarm status unavailable; check the URA app."
- Inserted in `_fire_digest` (top of the body) and in `_fire_held_summary`, computed **before** the `if not pending`
  early return (`NM:8943`): when the line exists and nothing is held, the held summary sends the line alone. The drain
  branch still runs.
- Trip-wire: a summary-only alarm with no rendered line for `NM_SUMMARY_LINE_TRIPWIRE_S` fires
  `nm.ls_summary_line_missing` (WARNING anomaly + one HIGH notify, `_ls_fire_anomaly` shape).

### 2.9 The two revival triggers from `PLANNING_nm_multi_alarm_repeat.md`

1. **In-memory backlog (parked, :229-232)**, trigger "a measured need for per-alarm in-memory fields on non-slot
   alarms". `_ls_progress` is such a field. Handled by making it a cache over DB truth (2.3): rebuilt at boot, resume
   and promotion, popped at ack/clear, cleared at kill/cancel, validated by `first_ts`. A missed sync point gives at
   worst one early or one duplicate page, never a lost alarm, because the DB rows (unacked) still define membership.
   The parked backlog stays parked.
2. **Accepted limit (:805-810)**, "revisit if alarms ever survive restarts routinely". The 6 h until-ack tail makes
   restart survival routine for leak and freeze (latch-only) and for unacked smoke/CO/flood. The limit concerns only the
   clear verdict for smoke/CO/flooding (raiser map in memory). Decision: keep the accepted limit; its repro still needs a
   config change mid-alarm. Recorded as triggered and re-accepted; the follow-up (seed raisers from the persisted row
   `sensor_id`) is carded as `NM-LS-RAISER-SEED-1`, not built here.

### 2.10 Post-ack re-fire (`_re_evaluate_hazard`, `NM:6130-6164`)

Today an acked but still-active hazard re-pages after cooldown as a full first alert on every channel, and the schedule
restarts each time. Proposed default (operator question 3): **one re-page on push + WhatsApp + iMessage, then the gentle
schedule anchored at that re-page**. Mechanically it already is a new episode (`async_notify` CRITICAL creates a new
first row, so `t0` = the re-page); the change is that the re-page goes to push + WhatsApp + iMessage (not Pushover,
not speech unless Q1 says otherwise) instead of every channel. Listed as emission site S9.

### 2.11 Channels

- First alert (`async_notify`): unchanged, every routed channel.
- Repeat to P: `_repeat_channels` = routed ∩ `NM_REPEAT_CHANNELS` (push). If empty, routed ∩
  `NM_REPEAT_FALLBACK_CHANNELS` (Pushover). If still empty, every routed channel. Never zero for a routed P.
- Escalating round for P: add routed ∩ `NM_REPEAT_ESCALATION_CHANNELS` (WhatsApp, iMessage).
- Owner fallback members (S2/S4): push to the derived phone only. They cannot escalate (the fallback config has no
  WhatsApp/iMessage handle); stated, accepted.
- All-clear (S7): the **union** of channels ever paged to P for that alarm this episode. `_ls_paged_this_boot[key][P]`
  becomes accumulate (`|=`), not overwrite (`NM:5089-5090`). So if the escalation reached P on WhatsApp, the all-clear
  does too.
- Speech: per operator question 1 (default: first alert + the escalation round only).

### 2.12 Recovery age bound

Decision: **never drop an unacknowledged life-safety alarm on any recovery path**. The single-slot path (`NM:9450-9473`,
reached when multi is off or derive returns `None`) applies the same rule as the multi path: drop (ack + `stale_on_boot`
audit row) only when Safety's clear verdict for the key is `cleared`; otherwise load it, however old.
`NM_RECOVERY_MAX_AGE_H` keeps applying to non-life-safety rows only. This is a pre-existing gap made reachable by the 6 h
tail; fixing it is in scope because INV-GENTLE-LS covers the restart path.

## 3. Falsifiable invariants

**INV-GENTLE-LS (paging never stops early).** While NM is enabled, not suppressed, and `NM_REPEAT_GENTLE_ENABLED` is
True, for every unacknowledged life-safety alarm K that Safety has not verified clear, on every reachable path (fresh
alert, second alarm, ack of another alarm, promotion, stop-on-clear of another alarm, restart with multi on or off,
derive failure, kill and resume, options save):

- (a) K not summary-only: a repeat timer is armed for no later than `due_at(K) + NM_REPEAT_DUE_SLACK_S`.
- (b) K summary-only (intruder past its last offset with a summary recipient): every summary any routed recipient
  receives contains K's line.
- (c) Every round in which K is due reaches every recipient routed for K on at least one channel.
- (d) K is never dropped by age on any recovery path (2.12).
- (e) The wall panel holds K's lease continuously (2.7).

Broken by: any reachable state where K is unacked, uncleared, not killed, and no timer is armed, or the timer is later
than due + slack, or a routed recipient gets zero channels in a due round, or a summary omits K, or recovery drops K by
age, or the panel lease lapses.

**INV-GENTLE-QUIET (no more than the schedule).** Same preconditions. Every message NM sends about an unacknowledged
life-safety alarm, including trip-wire and anomaly notices, is one of: the first alert; a page at a due time of an
alarm routed to that recipient (at most one per offset or tail index per alarm); the escalation to WhatsApp/iMessage
at a last offset (once per alarm); the post-ack re-page (2.10); the all-clear; a summary line; a trip-wire notice for a
real fault (due alarm unrouted, orphan, missing summary line). Broken by: a second page for the same offset, a page to
a recipient with nothing due, WhatsApp/iMessage outside an escalation, a speech repeat outside Q1's rule, or an
"unrouted" notice on a silent or not-due round.

**Kill switch.** `NM_REPEAT_GENTLE_ENABLED = False` restores pre-cycle cadence, channels and anchoring at every site
(the select stays retired and reads as `standard`, which both houses hold). Proven by a golden trace (D7).

## 4. Producer and consumer checks

| Value | Producer | Consumers |
|---|---|---|
| Next round time | `_ls_due_at` per key from `first_ts` + progress; min over keys | `_schedule_repeat` (`NM:5098`, trust), `_effective_repeat_interval_s` (`NM:5113`), `_repeat_phase` (`NM:5440`, display, `NM:1334`), new attribute `ls_next_due_at` (display) |
| Served index | `_ls_progress`, truth = per-key repeat audit rows via `get_ls_repeat_progress` | due test, escalation, summary-only status |
| Repeat channel set | gate (`NM:5582`) ∩ router ∩ `_repeat_channels` | S1, S3, S9 |
| All-clear channels | accumulated `_ls_paged_this_boot` | `_ls_send_text` (`NM:4857`) |
| Summary-only status | `_ls_due_at is None` | composer (line not headline), unrouted exemption, summary formatter, trip-wire |
| Summary line | `get_unacked_critical_episodes` (`db:5267`, healthy since v5.109.15, `None` on error) | `_fire_digest`, `_fire_held_summary` (trust: the only reminder an intruder gets after +10 min) |
| Has-summary set | `_summary_timer_ids` from `_setup_digest_timers` | intruder tail fallback |
| Select value | options flow (stored `standard` / absent) | removed readers `NM:5160`, `NM:5460`; `I:8681`; key stays in `_NM_C_KEYS` |

**Fire check.** Life-safety repeat path: 0 fires in 30 days at both houses, 0 life-safety CRITICAL rows ever. Existing
zero-fire coverage: `nm.ls_alarm_unrepeated`, `nm.ls_alarm_unrouted`. New producers and their trip-wires: summary line
→ `nm.ls_summary_line_missing`; progress rebuild → a WARNING log + anomaly `nm.ls_progress_unreadable` when
`get_ls_repeat_progress` returns `None` (fallback: treat as `i = −1` for offsets already past, which collapses to one
page, fail toward paging).

**Forward trace.** Page → phone (critical sound) → safe-word action → ack sweep (security-ack persons for intruder,
`_is_authorized_to_ack`). Summary line → reader → push action or safe-word reply on WhatsApp/iMessage → same sweep.

**Policy in the consumer.** Channel narrowing lives in the repeat and re-page send sites only. The router, the gate, the
first alert and non-repeat sends keep full sets.

## 5. Emission and decision sites

Sends (every one routes through `_repeat_channels` or is stated unchanged):

| # | Site | After |
|---|---|---|
| S1 | composer per-person loop `NM:5020` Pushover, `:5030` push, `:5041` WhatsApp, `:5051` iMessage | per-recipient due filter + `_repeat_channels` |
| S2 | composer owner fallback `NM:5075` | push only (unchanged), only when an alarm routed to the owner is due |
| S3 | slot-only loop (multi off) `NM:5637`, `:5646`, `:5656`, `:5665` | `_repeat_channels` |
| S4 | slot-only owner fallback `NM:5683` | unchanged, due-gated |
| S5 | TTS repeat `NM:5714` | per Q1 (default: escalation round only); never on silent rounds |
| S6 | panel lease `NM:5511-5537` + new renew timer (2.7) | every round + every ttl/2 |
| S7 | all-clear `_ls_send_text` `NM:4857`, `:4871-4891` | union of channels paged this episode |
| S8 | repeat audit row `NM:5719` | one pre-acked row per served key; one `repeat_summary_only` row per silent round |
| S9 | post-ack re-fire `_re_evaluate_hazard` → `async_notify` (`NM:6130-6164`) | per Q3 (default: push + WhatsApp + iMessage once) |
| S10 | trip-wire notices `NM:5601-5611` (unrouted), `NM:4632` (orphan), new summary-line trip-wire | unrouted exempts not-due and summary-only alarms |
| S11 | summaries `_fire_digest` `NM:8794`, `_fire_held_summary` `NM:8926` | summary line |

Decisions:

| # | Site | After |
|---|---|---|
| T1 | `_interval_at_age` life-safety branch `NM:5156-5167` | gentle on: not used for life safety; `_ls_due_at` instead |
| T2 | round hint `NM:4802-4808` | absolute soonest `due_at`, `first_ts`, progress |
| T3 | handover hint `NM:4045-4053` | same |
| T4 | `_effective_repeat_interval_s` `NM:5113` / `_schedule_repeat` `NM:5098` | delay computed from absolute time at arm |
| T5 | `reschedule_repeat_for_config_change` `NM:5408`, sole caller `I:8685` | caller block `I:8681-8690` removed; method kept (re-arm on any other future use), body uses T4 |
| T6 | `_repeat_phase` `NM:5440` | labels `ls_offset_<i>`, `ls_tail_<n>`, `summary_only` |
| T7 | anchor sites (table 2.4) | `first_ts` |
| T8 | boot `_recover_ls_multi` `NM:9302`, single-slot `NM:9440-9520`, resume `NM:1224-1238` | progress rebuild; age bound per 2.12; first round = soonest due (collapsed catch-up) |
| T9 | `_schedule_repeat` callers `NM:4117`, `4372`, `5418`, `5743`, `9520` | all use T4 |

## 6. Deliverables

### D1: schedule, due times, progress

`_ls_due_at`, `_ls_progress`, `get_ls_repeat_progress`, per-key audit rows, T1-T4, T7-T9.

- **Verify:** smoke pages at 300, 900, 1800, 23400, 45000 s and at no other time.
- **Verify:** timer firing 4 s early at an offset pages once; the next timer is for the next offset.
- **Verify:** restart at +7 min: no page at boot; next at +15. Restart at +49 min: one page at boot (with escalation),
  next at +6 h 30 min.
- **Verify (anchor, discriminating):** same-key re-raise at +20 min: next page at +30 (fix) vs +25 (re-anchored bug).
- **Verify:** a round whose sends take 20 s arms the next timer for the absolute due time (no 20 s drift).
- **Test:** `test_nm_gentle_smoke_offsets_then_tail`, `test_nm_gentle_early_fire_no_double`,
  `test_nm_gentle_restart_served_offset_not_repeated`, `test_nm_gentle_restart_missed_offsets_collapse`,
  `test_nm_gentle_reraise_keeps_first_ts`, `test_nm_gentle_load_slot_uses_first_ts`,
  `test_nm_gentle_single_slot_recovery_first_ts`, `test_nm_gentle_absolute_due_no_drift`,
  `test_nm_gentle_progress_db_error_fails_toward_paging`.
- **Live:** NM diagnostics attribute `ls_next_due_at` exists and reads `null` with no alarm (absent before deploy, so
  this discriminates).

### D2: rounds, per-recipient rules, silent rounds

- **Verify:** leak 0 + smoke 3 min routed to P: rounds at 5, 8, 15, 18, 30, 33 min; escalations at 30 and 33 only.
- **Verify:** K1 due routed to P1 only, K2 not due routed to P2 only: P1 gets a push, P2 nothing.
- **Verify:** intruder summary-only + smoke due: headline smoke, intruder as a line.
- **Verify:** silent round: no sends, no speech, one `repeat_summary_only` pre-acked row; `get_unacked_critical_episodes`
  output identical before and after; no `nm.ls_alarm_unrouted` anomaly or notice.
- **Verify:** smoke clears while intruder is summary-only: slot keeps silent rounds; all-clear to those smoke woke.
- **Verify:** ack smoke at 10 min with leak started at 2 min: next round at the leak's +15 (17 min).
- **Test:** `test_nm_gentle_union_of_due_times`, `test_nm_gentle_per_recipient_due_filter`,
  `test_nm_gentle_summary_only_never_headline`, `test_nm_gentle_silent_round_no_send_no_episode`,
  `test_nm_gentle_silent_round_no_unrouted_notice`, `test_nm_gentle_clear_leaves_intruder_silent`,
  `test_nm_gentle_ack_promotes_soonest_due`.
- **Live:** D8 drill.

### D3: channels

- **Verify:** +5/+15/tail rounds: push only to a P with all four routed; audit row `channel="companion"` (a missed S3
  site shows all four: discriminates).
- **Verify:** last-offset round: push + WhatsApp + iMessage once per P even with two alarms escalating.
- **Verify:** P without push → Pushover; with neither → all routed.
- **Verify:** all-clear after an escalation reaches P on push + WhatsApp + iMessage (union), not push only.
- **Verify:** first alert unchanged.
- **Test:** `test_nm_gentle_repeat_push_only` (S1 and S3, multi on/off), `test_nm_gentle_escalation_once_per_recipient`,
  `test_nm_gentle_push_fallback_chain`, `test_nm_gentle_all_clear_union_channels`,
  `test_nm_gentle_first_alert_unchanged`, `test_nm_gentle_owner_fallback_push_only`.
- **Live:** D8 audit rows.

### D4: summary line

- **Verify:** intruder past +10 min appears in the next summary of each routed recipient in `_summary_timer_ids`,
  digest-pref and immediate-pref; an immediate-pref P with nothing held still gets the line.
- **Verify:** gone after ack. DB error → "Alarm status unavailable" line, summary sent.
- **Verify:** all routed recipients life-safety-only, or all with unparseable times → 6 h tail pushes instead.
- **Verify:** trip-wire fires when no line was rendered for 25 h; not when it was.
- **Test:** `test_nm_gentle_summary_line_digest_and_held`, `test_nm_gentle_held_summary_line_before_early_return`,
  `test_nm_gentle_summary_line_cleared_on_ack`, `test_nm_gentle_no_summary_timer_falls_back_to_tail`
  (both causes), `test_nm_gentle_summary_line_db_error`, `test_nm_gentle_summary_line_tripwire`,
  `test_nm_gentle_summary_empty_case_unchanged` (no unacked alarm: digest body byte-identical to pre-cycle).
- **Live:** D8 drill second leg (intruder-class), else in-suite only, stated in the README.

### D5: panel lease, post-ack re-page, recovery bound

- **Verify:** lease held at tail − 1 s with default and max TTL.
- **Verify:** acked, still-active smoke re-pages once (per Q3 answer) and then follows the schedule from the re-page.
- **Verify:** multi off, unacked smoke 30 h old, Safety verdict `unknown`: loaded and paging after restart; verdict
  `cleared`: acked with `stale_on_boot`.
- **Test:** `test_nm_gentle_panel_lease_spans_tail`, `test_nm_gentle_post_ack_repage_channels`,
  `test_nm_gentle_single_slot_recovery_keeps_old_ls`.

### D6: retire the schedule select

- Remove the select from the CM quiet step (`CF:9955-10001`), the reader `_life_safety_repeat_schedule` and its uses
  (`NM:5160`, `NM:5460`), the re-arm block `I:8681-8690`.
- **Keep** `CONF_NM_LIFE_SAFETY_REPEAT_SCHEDULE` imported at `I:7120` and in `_NM_C_KEYS` (`I:7134`), so it stays in
  `_NO_LIVE_ATTR_KEYS` and `OPTIONS_RELOAD_SUPPRESS_KEYS`: a save where the key appears in `changed_keys` must never
  trigger a full entry reload (watchdog hazard). Keep the constant and value constants in `C:` with a "retired
  2026-12, stored values ignored" comment; same for `NM_REPEAT_FAST_START_S` / `_WINDOW_S`.
- Stored values: left in place, ignored, no migration. The options flow must carry unknown stored keys through a save
  (the builder confirms the CM options step merges into existing options rather than replacing them, cites the line,
  and tests it). An install on `urgent` (none known) loses 30 s paging; accepted.
- Strings (`strings.json` and `translations/en.json`): remove :1820, :1829 and the selector block :2898-2902; change
  :1924 (`nm_extra_life_safety_hazards` help) "repeats every 30 seconds until acknowledged" to "repeats at +5, +15 and
  +30 minutes, then every 6 hours until acknowledged". Fix `NM:282` "3=Silence repeats (30 min)": silence never gates
  CRITICAL (`NM:2420-2430`), so the text becomes "3=Silence non-critical alerts (30 min)".
- Test churn: update the nine files listed in section 1 (assertions on the select's presence or values; reload
  suppression tests must still find the key in the suppress set).
- **Verify:** quiet step renders without the select; saving it leaves Wigton's stored `standard` in options; the key is
  still in `OPTIONS_RELOAD_SUPPRESS_KEYS`.
- **Test:** `test_cm_quiet_step_no_schedule_select`, `test_cm_save_preserves_retired_schedule_key`,
  `test_nm_ignores_stored_schedule_value` (stored `urgent` → gentle), plus the existing reload-suppression tests green.
- **Live:** CM options quiet step at both houses shows no schedule select; `ssh wigton` read of `core.config_entries`
  still holds `nm_life_safety_repeat_schedule: standard` after an options save.

### D7: kill-switch golden

Before any code change, record a golden trace at the `pre-review` baseline tag (send calls with channels and order,
timer delays, audit rows) for: smoke alone over 25 h, intruder alone over 2 h, leak + smoke, restart mid-ladder, multi
off. Commit it under `quality/tests/fixtures/nm_repeat_golden_pre_gentle.json`. `test_nm_gentle_kill_switch_matches_golden`
replays each scenario with `NM_REPEAT_GENTLE_ENABLED = False` and diffs per site (S1, S3, T1, S8). Exceptions allowed in
the diff, and only these: 2.12 recovery bound and the `_ls_paged_this_boot` union, which are bug fixes that apply with
the switch off too (listed in the test).

### D8: operator-attended drill

At the deploy checkpoint, operator awake and present (no restart or drill while the house sleeps). Leg 1: raise a
test smoke CRITICAL at Madrone through an existing safety path the builder identifies and cites (no new test hook; if
none exists, say so and keep the path in-suite). Observe: first alert on all channels; push at +5 and +15; push +
WhatsApp + iMessage at +30; ack; all-clear on the union. Leg 2 (optional): intruder-class alarm via Security's armed
entry path, observe +2, +10, then a silent round row and the line in a forced summary. Evidence: per-key audit rows
`ls_idx_0..2` with their `channel` values. Declined → README records the path as in-suite only.

### D9: docs

`docs/Coordinator/NOTIFICATION_MANAGER.md` repeat section; `AUDIT_nm_alerts_simplicity.md` principle A wording; README;
card `NM-LS-RAISER-SEED-1` (2.9).

## 7. Paths for reviewer D

Second alarm during the first's offsets; ack of the slot with others unacked; stop-on-clear of the slot with an intruder
summary-only; kill and resume across an offset; restart at exactly +30 min (window is half-open: served index rebuilt
from rows, so +30 is either served or due, never both); restart at +49 min; multi off; derive returns `None` at boot;
`get_ls_repeat_progress` errors; recipient with only WhatsApp; intruder routed only to a life-safety-only resident;
summary DB error; options save of any CM key during a REPEATING alarm; timer early by under 5 s; `first_ts` missing
(`_age_s` 0: treated as just started, next page +5 min, never "no page"); same-key re-raise during REPEATING; post-ack
re-fire while another alarm is in its tail; panel TTL set to 1 min and to 240 min; `NM_REPEAT_LIFE_SAFETY_ONLY = False`.

## 8. Knobs

All rung 1 (module constants in `C:` beside the ladder): life-safety cadence is a reviewed safety contract (precedent
`C:5248-5249`), and the operator asked for fewer settings.

| Knob | Value | Why | Kill / edge semantics |
|---|---|---|---|
| `NM_REPEAT_GENTLE_ENABLED` | `True` | master switch | `False` = pre-cycle behaviour (D7) |
| `NM_LS_REPEAT_OFFSETS_S` | `(300, 900, 1800)` | +5/+15/+30 | import-time assert: non-empty, ascending; last = escalation offset |
| `NM_LS_REPEAT_TAIL_S` | `21600` | every 6 h | assert > 0: the tail cannot be switched off by a constant |
| `NM_INTRUDER_REPEAT_OFFSETS_S` | `(120, 600)` | +2/+10 | non-empty, ascending; last = escalation offset |
| `NM_SUMMARY_TAIL_HAZARDS` | `frozenset({"intruder"})` | summary-only after offsets | empty = every life-safety token on the smoke schedule |
| `NM_REPEAT_CHANNELS` | `("companion",)` | push only | |
| `NM_REPEAT_FALLBACK_CHANNELS` | `("pushover",)` | no-push recipients | then every routed channel |
| `NM_REPEAT_ESCALATION_CHANNELS` | `("whatsapp", "imessage")` | two bridges | empty = no escalation |
| `NM_REPEAT_SPEECH_ON` | `"escalation"` | Q1 default | `"first_only"` / `"every_page"` |
| `NM_LS_REPAGE_CHANNELS` | `("companion", "whatsapp", "imessage")` | Q3 default | empty = today's full first alert |
| `NM_REPEAT_DUE_SLACK_S` | `5` | timer jitter | 0 = exact |
| `NM_SUMMARY_LINE_TRIPWIRE_S` | `90000` (25 h) | one daily summary + slack | 0 disables the trip-wire only |

Panel renew interval is derived (`ttl/2` of the existing panel lease TTL knob), not a new number.
`NM_LS_ORPHAN_RENOTIFY_S` (3600) stays: it now throttles only real faults (2.6).

## 9. Non-goals

- First-alert routing, severity, quiet hours, mutes, DND.
- Non-life-safety CRITICALs (still sent once).
- Stop-on-clear rules, which hazards clear, the dead-sensor rule, ack authority, owner-fallback membership.
- Pushover priority 2 (a second repeat engine outside URA).
- A per-person or UI schedule choice.
- Perimeter / exterior_person.
- What Security raises as intruder, or its severity.
- A new test-alarm button.
- Seeding Safety's raiser map from rows (carded, 2.9).
- Deleting retired constants.

## 10. Tier

**Tier 3.** The change threads due times and channel sets through the life-safety repeat state machine with eleven
send sites and nine decision sites (Bug Class #53), a wrong path leaves an alarm unpaged, and the area has had
multi-review cycles (v5.109.14, v5.109.15). New DAO (`get_ls_repeat_progress`) and a changed audit-row shape (one row
per served key) also meet the Tier 2-DB trigger; the Tier-3 framings cover it with A including data integrity. Build:
`ura-super-builder`. Reviews: A local correctness + data integrity (due arithmetic, collapse, fallback, audit rows),
B state machine (promotion, restart, kill/resume, timers, panel renew timer lifecycle), C per-site source mutation
(S1, S3, S7, S8, S10, T2-T4, T7, T8, summary insertion), D adversarial completeness on both invariants, G goal fidelity.
Operator checkpoint before deploy.

## 11. Operator questions and tell-the-operator list

Tell the operator (no answer needed):

- An intruder alarm goes quiet after +10 min only if someone who gets intruder alarms has a daily summary. If nobody
  does, it keeps a push every 6 h instead.
- The summary is daily, about 08:00, for most people (evening too for digest-pref people). An intruder unacknowledged at
  08:05 is next mentioned the following morning.

Questions, each with a recommended default (the build uses the default unless answered otherwise):

1. **Speech announcements on repeats**: follow the gentle schedule, or only the first alert? Recommended: first alert
   plus the escalation offset only (+30 min smoke, +10 min intruder).
2. **Pushover in repeats**: Recommended: no, push only; Pushover only as the fallback for someone without phone push.
3. **Re-page after an acknowledgement when the hazard is still active**: Recommended: one re-page on push + WhatsApp +
   iMessage, then the gentle schedule anchored at that re-page.
4. **Retire the urgent / fast_start schedule setting**: Recommended: retire; neither house uses urgent (Madrone default,
   Wigton `standard`).

### Operator answers (binding, 2026-12-25)

1. **Speech**: "Hmm. No announcement yet or builds it but needs to be activated and a speaker set. First alert only."
   Spoken announcements of a life-safety alarm happen ONLY when TTS is explicitly enabled AND a speaker is configured
   (default off), and when on, on the FIRST alert only, never on a repeat. Reuse the existing fields
   `CONF_NM_TTS_ENABLED` (`const.py:5164`, gate `_channel_qualifies` `NM:8686`) and `CONF_NM_TTS_SPEAKERS`
   (`const.py:5166`, `_send_tts` returns with no speakers `NM:3777-3779`); no new config field.
   `NM_REPEAT_SPEECH_ON = "first_only"`. Found live (read-only, `core.config_entries`): Madrone `nm_tts_enabled: false`
   with 5 Sonos speakers set; Wigton `nm_tts_enabled: false`, no speakers. So no house speaks today.
2. **Pushover**: "No, phone push only." Plan default (Pushover only as the fallback for someone without push).
3. **After ack with the hazard still present**: "Stay quiet." Acknowledged means no re-page until the hazard clears
   and comes back (a new episode raised by its producer). Overrides the 2.10 default of one re-page. The only NM-side
   post-ack re-page is `_re_evaluate_hazard` (`NM:6130-6166`); under the gentle switch a still-active life-safety
   hazard is not re-fired there (knob `NM_LS_POST_ACK_REPAGE = False`; `True` = pre-cycle re-fire). Producers raise a
   new CRITICAL only on a new hazard, a severity change, or a relapse inside the pending-clear window
   (`safety.py:2523-2538`), i.e. "cleared and came back"; those pass as new episodes.
4. **Retire urgent / fast_start select**: plan default (operator did not object).

## 12. Review findings → resolution

| Finding | Where resolved |
|---|---|
| Completeness HIGH-1 panel lease lapses in tail | 2.7, S6, D5, INV (e) |
| Completeness HIGH-2 unrouted notice on silent rounds | 2.6, S10, D2, INV-GENTLE-QUIET |
| Completeness HIGH-3 `_NM_C_KEYS` + nine tests | D6 |
| Completeness MED-1 / BP: post-ack re-fire | 2.10, S9, D5, Q3 |
| Completeness MED-2 / BP HIGH-3 anchor sites | 2.4, T7 |
| Completeness MED-3 all-clear overwrite | 2.11, S7, D3 |
| Completeness MED-4 / BP MED-5 per-recipient rules | 2.5, D2, D3 |
| Completeness MED-5 revival triggers | 2.9 |
| Completeness MED-6 24 h drop | 2.12, D5, INV (d) |
| BP HIGH-1 served offset | 2.2, 2.3, D1 |
| BP HIGH-2 relative hint | 2.5, T2-T4, D1 |
| BP MED-1 summary early return | 2.8, D4 |
| BP MED-2 has-summary predicate | 2.8 (`_summary_timer_ids`) |
| BP MED-3 hollow golden | D7 |
| BP MED-4 silent audit row | 2.6, D2 |
| LOW strings / text (completeness LOW-1) | D6, 2.6 |
| LOW live checks (completeness LOW-2, BP LOW-2) | D1 Live, D4 Live + D8 leg 2 |
| LOW owner fallback escalation (completeness LOW-3) | 2.11 |
| LOW safe-word wording (BP LOW-1) | 2.8 |
| LOW half-open restart window (BP LOW-3) | 2.3 (no re-escalation duplicate), section 7 |
| LOW `reschedule_repeat_for_config_change` callers (BP LOW-4) | T5 |
| `NM_CRITICAL_REPEAT_INTERVAL` unused | section 1 REUSE table |
| Goal G1-G5 | §11 questions 1, 2, 4 and the tell list |
