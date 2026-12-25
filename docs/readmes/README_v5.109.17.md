# URA v5.109.17: gentle life-safety repeat schedule

Card: NM-REPEAT-SCHEDULE-GENTLE-1

Plan (contract): `docs/planning/PLANNING_nm_repeat_schedule_gentle.md` (rev 2) with the operator answers of
2026-12-25 in section 11. Tier 3.

## Invariants
- **INV-GENTLE-LS (paging never stops early):** while NM is on, not suppressed and the gentle switch is on, every
  unacknowledged life-safety alarm that Safety has not verified clear has a repeat timer armed no later than its due
  time + 5 s; every due round
  reaches every routed person on at least one channel; no recovery path drops it by age; the wall panel keeps its lease.
- **INV-GENTLE-QUIET (no more than the schedule):** NM sends nothing about an unacknowledged life-safety alarm except
  the first alert, a page at a due time (at most once per offset or tail page), the WhatsApp + iMessage escalation at
  the last offset (once), the all-clear, a summary line, and trip-wire notices for real faults.

## What changes
- **Smoke, CO, flood, leak, freeze, fire and extras:** first alert everywhere (unchanged). Then phone push at +5 and
  +15 min, push + WhatsApp + iMessage at +30 min, then a push every 6 h until acknowledged. Before: the same alarm
  paged every 5 min for an hour (59 rounds in 25 h in the golden trace); intruder paged every 30 s.
- **Intruder:** push at +2 and +10 min (+10 adds WhatsApp + iMessage), then a phone push every 6 h until
  acknowledged, AND a "Still unacknowledged: ..." line in every digest / held summary (operator G2, 2026-12-25:
  "Add a 6-hourly push").

  | Alarm | Fast repeats | Escalation (once) | After |
  |---|---|---|---|
  | Smoke, CO, flood, leak, freeze, fire | +5, +15, +30 min (push) | +30 min: WhatsApp + iMessage | push every 6 h |
  | Intruder | +2, +10 min (push) | +10 min: WhatsApp + iMessage | push every 6 h + summary line |
- **Age is from the alarm's first row**, everywhere (re-raises, promotion, restart). Restarts never re-page a served
  offset; missed offsets collapse into one page.
- **Speech:** spoken alarms only on the first alert, and only when TTS is enabled with speakers set (operator Q1).
  Found 2026-12-25: Madrone `nm_tts_enabled` false with 5 Sonos speakers configured; Wigton `nm_tts_enabled` false, no
  speakers. Neither house speaks today; this cycle does not change that.
- **After an ack** with the hazard still present: stay quiet until it clears and comes back (operator Q3). This holds
  on both paths: NM's post-cooldown check, and a re-raise by Safety (its 1-min dedup and its severity-change
  re-dispatch). A re-raise at the same or lower severity writes one pre-acked `ls_acked_still_present` audit row and
  pages nothing; a higher severity pages as a new first alert. Every life-safety alarm an ack covers is recorded,
  not only the slot alarm. A record ends when Safety removes the hazard: Safety now counts, per type and location,
  every removal from its active set (verified clear after the 300 s hold, flood dry-out, manual clear, clear-all,
  teardown), and stamps the count with a per-instance token so a rebuilt Safety never matches (`hazard_clear_count`). NM stores that count at
  the ack and checks it at every re-raise: a changed count (cleared and came back) or no readable count pages; an
  unchanged count (the same hazard, or a relapse inside the hold) stays quiet. The 60 s poll only prunes.
- **All-clear** goes out on every channel a person was paged on, the first alert's channels included (it used to
  follow only the last round's channels). An alarm that clears before its first repeat still gets one.
- **Every open alarm's due time is rebuilt at load** (boot, kill-switch resume, promotion after an ack): the first
  timer is a 1 s planning round, so an older alarm that is not in the slot never pages late.
- **Summary-only mode is retained but off** (`NM_INTRUDER_SUMMARY_ONLY = False`, operator G2). Set True to stop the
  intruder's 6 h push for people whose summary can carry the line (armed timer AND a deliverable channel), per person.
- **Panel renew** stops on ack, clear, stay-quiet, kill and unload, and never re-asserts an alarm that ended while it
  was reading the DB.
- **Recovery:** an unacknowledged life-safety alarm is never dropped by age at boot (multi-alarm off too); it is
  acknowledged at boot only when Safety verifies it cleared.
- **Retired:** the options-flow select "Smoke, CO and flood repeat schedule". Stored values stay in the config entry and
  are ignored. The first-alert footer now reads "3=Silence non-critical alerts (30 min)".
- **New diagnostics:** `ls_next_due_at`; `repeat_phase` labels `ls_offset_<i>`, `ls_tail_<n>`, `summary_only`.
- **New trip-wires:** `nm.ls_summary_line_missing`, `nm.ls_progress_unreadable`.

## Knobs (all rung 1, `const.py`)
| Knob | Default | Why rung 1 |
|---|---|---|
| `NM_REPEAT_GENTLE_ENABLED` | True | kill switch; False = pre-cycle cadence (golden-proven) |
| `NM_LS_REPEAT_OFFSETS_S` | (300, 900, 1800) | life-safety schedule change needs review |
| `NM_LS_REPEAT_TAIL_S` | 21600 | same |
| `NM_INTRUDER_REPEAT_OFFSETS_S` | (120, 600) | same |
| `NM_SUMMARY_TAIL_HAZARDS` | {"intruder"} | which alarms follow the intruder offsets |
| `NM_INTRUDER_SUMMARY_ONLY` | False | operator G2; True = summary-only instead of the 6 h push |
| `NM_REPEAT_CHANNELS` / `NM_REPEAT_FALLBACK_CHANNELS` / `NM_REPEAT_ESCALATION_CHANNELS` | companion / pushover / whatsapp+imessage | channel policy |
| `NM_REPEAT_SPEECH_ON` | "first_only" | operator Q1 |
| `NM_LS_POST_ACK_REPAGE` | False | operator Q3 |
| `NM_REPEAT_DUE_SLACK_S` | 5 | timer jitter tolerance |
| `NM_SUMMARY_LINE_TRIPWIRE_S` | 90000 | 25 h; 0 disables the trip-wire |
| `NM_LS_ACKED_CLEAR_POLL_S` | 60 | how often NM prunes acknowledged records Safety has verified clear (housekeeping only) |

## Live validation (prospective)
- **Live:** `sensor` NM diagnostics attribute `ls_next_due_at` exists and is `null` with no alarm (absent before).
- **Live:** CM options, Quiet Hours step, at both houses: no "Smoke, CO and flood repeat schedule" field.
- **Live:** after a CM options save at Wigton, `ssh wigton` `core.config_entries` still holds
  `nm_life_safety_repeat_schedule: standard`, and no URA reload happened.
- **Live (D8, operator present and awake only):** raise a test smoke via the existing `test_safety_hazard` service
  (Safety, `safety.py` ~3047, shares `_hazard_notification_action`). Observe first alert on all channels; push at +5
  and +15; push + WhatsApp + iMessage at +30; ack; all-clear on the union. Evidence: per-key audit rows
  `route_reason='repeat'`, `matrix_branch` `ls_idx_0..2`, `channel` `companion` / `companion` /
  `companion,imessage,whatsapp`. Declined = in-suite only (`quality/tests/test_nm_gentle.py`).
- **Live:** no `nm.ls_progress_unreadable` or `nm.ls_summary_line_missing` anomaly after restart.

## Known limits
- **Restart during an acknowledged, still-present alarm pages once (deliberate).** The acknowledged records live in
  memory only and are not rebuilt at load: rebuilding from old acks risked silencing a genuinely new fire (review
  D2R-HIGH-2). After a restart, Safety's re-raise of a hazard that was acknowledged and never cleared pages once as a
  new episode. Rare: it needs a restart while an acknowledged alarm is still present.
- **One extra page after a crash mid-round (accepted, reviews D-LOW-2 / B-LOW-3).** The progress row is written after
  the send. If HA dies between the send and the row, the restarted NM does not know the offset was served and pages
  it once more. Writing the row first would risk the opposite (a row for a page that never went out), which loses a
  page; one duplicate is the safer side.
- **A severity increase over an acknowledged CRITICAL cannot happen today:** CRITICAL is the top level, and only a
  CRITICAL takes the repeat slot. The increase rule pages correctly if an ack is ever recorded at a lower level.
- **Operator answers 2026-12-25:** G2 "Add a 6-hourly push" (built: the intruder 6 h push runs alongside the
  summary line); G3 keep the one WhatsApp + iMessage escalation at the last fast repeat (as built).

## Not done here
- `NM-LS-RAISER-SEED-1` (seed Safety's clear raisers from the persisted row after a restart, plan 2.9): to be carded.
