# PLANNING: Alerts cycle 1: noise, no void, out-of-box defaults (NM-ALERTS-SIMPLICITY-1)

Card: NM-ALERTS-SIMPLICITY-1 (`docs/planning/kanban.data.yaml:33236`). Folds HVAC-S10-NOTIFY-UNDELIVERED-1 (parked).
Sources: `AUDIT_nm_alerts_simplicity.md` (§5, §7, §8, §9 items 0+1, §11), `AUDIT_nm_alerts_usage_2026_12_22.md`.
Plan reviews folded: `REVIEW_plan_nm_alerts_cycle1_completeness.md`, `REVIEW_plan_nm_alerts_cycle1_buildpredict.md`
(every CRITICAL, HIGH and MEDIUM is settled in the text below; the disposition table is §10).
Date: 2026-12-23. Code on `develop` HEAD `666b13e63`. Plan only. Line numbers are `notification_manager.py` (NM)
unless another file is named. **Tier 3.** Build approved by the operator 2026-12-23. Operator checkpoint again before
deploy.

Operator decisions (binding):
- 2026-12-22: "1 operator gets alerts by default. Only life safety goes to others by default."
- 2026-12-22: "2 recommendations is fine". Security while someone is home and awake gets one quiet push, no siren and no
  repeat.
- 2026-12-23: "Yes, in this change". Only life-safety alerts repeat until acked. Every other CRITICAL pages once.
- 2026-12-23: "we should also cap repeats for this category and tier them to only the most critical. Routine write
  divergences that usually converge (check if and when it does) might not qualify."
- 2026-12-23: cars at night while the house sleeps stay in the morning summary. No change.
- 2026-12-23, recorded as the operator's call: if the saved recipient list is empty, life safety still goes to the
  owner, with a WARNING log and a Repairs issue. Everything else respects the empty list.
- 2026-12-23: Madrone override saved as config at 00:3x. `envoy_write_verification` and `generator` route CRITICAL to
  companion + WhatsApp and HIGH to companion only, next to `exterior_person`.

HVAC STATE_OF_PLAY and the presence docs were not read. No HVAC or presence code is in scope. The HVAC card folded here
is a pure NM delivery question. If the builder opens any `hvac*.py`, it reads the HVAC STATE_OF_PLAY first.

---

## 0. Shape

The cycle has seven deliverables:

| | Deliverable | Kind |
|---|---|---|
| D1 | Make the life-safety floor real: rate limiter and silence never drop life safety at HIGH; a recipient whose floors yield no channel falls back to one enabled channel; the owner gets life safety even when nobody else is configured | NM gates |
| D2 | No void: every non-life-safety alert that reaches no channel lands in the recipient's next summary, at the six sites where it disappears today | NM delivery |
| D3 | Page once: only life safety enters the repeat/ack engine | NM repeat engine |
| D4 | Home and awake security: one quiet push | NM delivery |
| D5 | Summary grouped by hazard and place | NM render |
| D6 | Out-of-box defaults on a house that never saved the form: owner gets everything, other residents with the phone app get life safety only | NM recipients |
| D7 | Measure whether write-verification divergences and generator runs settle by themselves, then re-grade those producers' severity from the data | probe, then energy producers |

D0 is a read-only check of v5.109.13. The Madrone override is already done as config (§1.4). Stored values are never
rewritten. D1 adds one narrow, named exception for life safety.

---

## 1. Institutional context verified

### 1.1 Greps run and REUSE / NEW verdicts
| Piece | Verdict | Evidence |
|---|---|---|
| V1: global quiet-hours early return | EXISTS. Writes no row, and its counter is memory-only | `:1845-1887` (`_quiet_suppressions += 1; return False`); exported at `sensor.py:9821` |
| V2: per-person DND skip | EXISTS. Writes an audit row only | `:2213-2252`. The test is on **`effective_pref`**: HIGH/CRITICAL and image alerts are coerced to IMMEDIATE at `:2194-2199`, so digest-pref people hit it. Every live void (17 Madrone, 21 Wigton) is a digest-pref person at HIGH |
| V3: router allowed no channel / nothing fired | EXISTS | outcome `:2482-2505`. The fallback at `:2425-2449` covers only `effective_pref==DIGEST` + `legacy_fallback` |
| V4: summary reader skips HIGH | EXISTS | `database.py:4925-4931` `severity IN ('LOW','MEDIUM')` |
| V5: no summary timer unless stored pref is digest | EXISTS | `_setup_digest_timers` `:6341-6347` |
| V6: failed send counted as fired | EXISTS | `_send_companion` `:2797`, `_send_pushover` `:2734` and `_send_imessage` `:3011` swallow errors and return None. The loop appends unconditionally (`:2323`). WhatsApp alone returns a bool (`:2363`) |
| Rate limiter exempts only CRITICAL life safety | EXISTS | `_channel_ready` / `_take_channel_once` (`:5627-5690`, `life_safety = severity == CRITICAL and ...`); `_enqueue_overflow` `:912` is an honest drop with no replay |
| Silence drops non-CRITICAL life safety | EXISTS | `:1890-1896` |
| Floors / overrides can give life safety ∅ | EXISTS | router `:6007-6048`; only mutes are cleared for life safety (`:6015`) |
| Repeat/ack slot | REUSE | `_enter_alerting` `:3267`; its delivered-only branch (`:3285-3299`, ack the rows, take no slot) is the page-once shape |
| Quiet (no siren) send form | REUSE | `async_notify(..., quiet=True)` `:1752`, `:1770-1777` |
| Security hazard set | REUSE | `NM_SECURITY_HAZARDS` `const.py:2852-2855` |
| House states | REUSE | `HouseState` `domain_coordinators/house_state.py:56-66`; NM reads `coordinator_manager.house_state` (`:5536`) |
| Summary fallback row | REUSE | `log_notification(..., NM_DIGEST_FALLBACK_CHANNEL, 0, dry_run=...)` (`database.py:4777`, `dry_run` param exists) |
| No-route summary line, trip-wire | REUSE unchanged | `_fire_digest` `:6433-6449`, `count_no_route_since` `database.py:4980`, `_maybe_fire_no_route_tripwire` `:2573` |
| Mark race guard | REUSE unchanged | `mark_digest_delivered(person_id, max_id)` `database.py:4938` |
| Router + branch label | REUSE + extend | `_route_for_recipient` `:5967`, `_route_branch_label` `:6079`, `_legacy_matrix_key` `:6108-6146`, `_migrate_legacy_severity_to_matrix` `:6162-6205` |
| Life-safety predicate (base set + extras) | REUSE | `is_life_safety_hazard` `_nm_cycle_a.py:264` |
| Owner | REUSE HA | `hass.auth.async_get_owner()` (`homeassistant/auth/__init__.py:242-245`) |
| Person ↔ user, residents, phones | REUSE | `person_ids.person_state_for_user_id`; `garage_derive.person_user_id` `:281`, `mobile_app_entries` `:264`, phone OS match `:343`/`:390` (`GARAGE_PHONE_OS_NAMES`); `is_resident` `security_lock_regime.py:193` |
| Phone notify service name | REUSE HA's naming rule, checked against the live service | HA legacy notify `slugify(f"{prefix}_{name}")` (`notify/legacy.py:284`); mobile_app targets keyed by `entry.data["device_name"]` (`mobile_app/notify.py:53-61`); then `hass.services.has_service`. A miss is logged and counted |
| Repairs issue | REUSE pattern | `ir.async_create_issue` (`__init__.py:992`) |
| Write-verification producer | REUSE (re-grade) | `energy_write_verify.py` `_maybe_fire_nm` `:1816-1858` (once per surface/alert_type/day; severity is set by the caller), callers `:777, :886, :1072, :1362, :1670, :1723, :1797, :2218, :2614, :2806, :2858`; verify window `DEFAULT_WRITE_VERIFY_WINDOW_S` (`:37`, `:185`) |
| Generator producer | REUSE (re-grade) | `energy.py:8488-8496` (`_send_nm_alert`, severity from `check_alerts()` in `energy_circuits.py`) |
| New constants | NEW, rung 1 | §6. No new CONF_*, no options field, no Number, no schema change. A grep of `const.py` and `energy_const.py` finds no hold/page-once/home-quiet/converge constants |
| Derived-recipient accessor and in-memory flags | NEW | no stored or derived recipient layer exists; grep `CONF_NM_PERSONS` across the package (§4) |

### 1.2 Prior plans and memory
`PLANNING_nm_cycle_c_routing_matrix.md` (router layers; explicit override is authoritative routing, life safety skips
mutes); `PLANNING_nm_cycle_c2_routing_ui.md` (life-safety list additive-only); `PLANNING_nm_overhaul_2026_07.md` (life
safety repeats ≤ 30 s whatever the settings); `PLANNING_safety_nm_refire.md` (latch until ack); `AUDIT_nm_no_channel_fired_2026_11_13.md`
+ NM-NO-CHANNEL-FIRED-1 code; `PLANNING_garage_one_step_turn_on.md` (derive, explicit wins, phones only);
`PLANNING_perimeter_alert_storm_and_routing.md` + `README_v5.109.13.md` (one alert per visit; its parked "overrides
widen past the floor" trigger is not fired by this cycle); `PLANNING_envoy_write_verification_and_redundancy.md` (W-6,
cited by `energy_write_verify.py:5`). Memory: `feedback_alert_latency_over_precision`, `feedback_quiet_on_non_events`,
`feedback_no_shadow_mode_day1_correct`, `feedback_registry_not_name_guessing`.

### 1.3 Measured (read-only, `ssh ha` / `ssh wigton`, `notification_log`, 2026-12-22/23)
| Question | Madrone | Wigton |
|---|---|---|
| Void rows by site | V2 7 HIGH + 3 LOW, V3 7 LOW | V2 21 HIGH |
| Stored recipients | 1, digest-pref | 1, digest-pref |
| `delivered=0` real rows (backlog the summary would read) | 2, both today | 23, all from 12-22 (queued for the 08:00 summary) |
| Summary items, 30 d: raw → (day, title, location) → (day, hazard) | 2,617 → 1,174 → 328 | 54 → 25 → 8 |
| Non-life-safety CRITICAL per hazard, 30 d | exterior_person 313, envoy_write_verification 12, generator 5 | exterior_person 5 |
| Write-verification events, 30 d (distinct titles × times) | about 12 events (`not applied: charge_from_grid` ×7, `reverted` ×2, `reserve_soc` ×1, `self-heal loop` ×1); 139 CRITICAL rows = channels × repeats; one operator ack (12-22) | — |
| Generator CRITICAL sends | 11-25 12:33, 12-01 11:59, 12-09 22:05 + 23:05, 12-16 12:36 CST | — |

The generator times fit a weekly midday exercise (three runs) plus one night event (12-09) that may have been a real
outage. D7 checks this.

**Coordinator fixture (Wigton 12-22 16:15-17:24):** four Kitchen "Overheat warning" rows (100.2, 114.4, 105.3 F) plus
one low-humidity row, all `channel=digest delivered=0`. These are queued, not void. They are the must-not-duplicate
case in D2. Overheat is a flat ≥ 100 F (`safety.py:653`, `:2185`). Room-aware or cooking-aware bands are follow-up
card SAFETY-OVERHEAT-COOKING-CONTEXT-1, to be minted at build dispatch.

### 1.4 Config-first
- The Madrone CRITICAL fan-out for `envoy_write_verification` and `generator` is DONE as config (operator, 12-23). A
  code fan-out cap stays parked. Revival trigger: a fresh install can derive three or more channels.
- Config can't fix the voids, page-once, home-awake quiet or derivation. Each needs code.

---

## 2. Falsifiable invariants

- **INV-LS.** For an alert whose hazard passes `is_life_safety_hazard` (base set ∪ extras) at severity ≥ HIGH, for every
  recipient: a send is attempted on at least one channel that has a handle and is enabled. The alert is never held for
  the summary. If it is CRITICAL, it enters the repeat engine.
  **Explicit exceptions (the only ones):**
  - the kill switch or dry run;
  - the dedup window (`:1947`; re-pages belong to the repeat engine);
  - a stored hazard override or matrix row that names this hazard/severity with an explicit channel set, which is
    authoritative per the Cycle C ruling;
  - a recipient with no enabled channel holding a handle.
  The recipient-less owner fallback in INV-LS-OWNER covers the house as a whole.
  **Break:**
  - a HIGH `water_leak` after the rate limiter empties;
  - a HIGH leak during silence;
  - a stored companion floor of CRITICAL with a HIGH leak;
  - D2's held branch catching smoke;
  - an extra life-safety hazard filtered out of a derived resident because the base set was tested instead of the
    union.
- **INV-LS-OWNER.** If a life-safety alert ≥ HIGH would reach no channel for any recipient, it is sent to the owner's
  derived phone service, whatever the stored recipient list or channel enables. A WARNING is logged, and the Repairs
  issue `nm_no_life_safety_recipient` is raised. If the owner has no phone app, the Repairs issue says so.
  **Break:** a saved empty `nm_persons`, or a click-through save with every channel False, and a smoke alarm.
- **INV-NO-VOID.** For every recipient R and every non-life-safety alert A that reaches R's routing decision, exactly
  one of these holds:
  - a send call to some channel returned success for R;
  - exactly one summary row for R exists (`delivered=0`, `dry_run` = the current dry-run state), and R's next summary
    reads it;
  - A was stopped by an explicit stop or a duplicate gate.

  The explicit stops are: kill switch, dry run, a stored override or matrix row that sends A nowhere, a mute, stored
  `delivery_pref=off`, the `life_safety_only` class filter, and an operator silence window (C4b, perimeter safe word).
  The duplicate gates are dedup and boot-settle. The rate limiter is **not** a duplicate gate: a denied token is a
  void. A failed send is a void.
  **Break:**
  - Wigton, Sleep, digest-pref person, HIGH `exterior_vehicle` (V2);
  - a held HIGH row the summary skips (V4);
  - a recipient with no summary timer (V5);
  - companion raises and the audit row says `accepted` (V6);
  - Madrone's companion+WhatsApp override with the rate limiter closed (V3, non-legacy branch).
- **INV-EXPLICIT.** If a key exists in the Coordinator Manager options, routing reads that stored value verbatim.
  Derivation fills only absent keys, and each key is checked separately. The single exception is INV-LS-OWNER plus the
  life-safety floor fallback in D1.3. Both act only where the stored config would send a life-safety alert to no
  channel. **Break:** Madrone's or Wigton's routing decision for any (hazard, severity) in the 30-day log differs from
  pre-cycle, except at those two named points.
- **INV-ONE-PER-EVENT.** One alert gives each recipient at most one summary row and at most one first-fire call per
  channel. A repeat round never writes a summary row. **Break:** V1 holds the row and the per-person loop holds it
  again; or the `:2425` fallback and a new held write both fire.
- **INV-REPEAT-LS-ONLY.** Only alerts that pass `is_life_safety_hazard` take the repeat/ack slot or are re-sent. Every
  other CRITICAL is sent once and its rows are acked at once. Life safety's repeat schedule is unchanged. **Break:**
  a `generator` CRITICAL followed by a repeat round, or a non-life-safety active slot restored at boot that resumes
  repeating.
- **INV-HOME-AWAKE-QUIET.** An `NM_SECURITY_HAZARDS` alert while the house state is in `NM_HOME_AWAKE_STATES` is sent in
  the quiet form: no critical sound, no Pushover siren, no panel/TTS/lights, no repeat. **Break:** a CRITICAL
  exterior_person in `home_day` with `critical: 1` on the companion payload.
- **INV-LS-ONLY-RESIDENT.** A derived recipient flagged `life_safety_only` receives nothing for a non-life-safety alert:
  no send, no summary row, no summary timer. **Break:** a HIGH `lock_unverified` that gives that resident a held row.

---

## 3. Producer and consumer checks

| Value | Producer and dependency health | Consumers (trust vs display) | Fire check / trip-wire |
|---|---|---|---|
| Held-for-summary row | `_queue_summary_row` (D2) at V1, V2, V3, V6; `log_notification(..., NM_DIGEST_FALLBACK_CHANNEL, 0, dry_run)` + audit row `bucket_outcome=NM_BUCKET_HELD_FOR_SUMMARY` | `get_pending_digest` (display), `mark_digest_delivered` (state), live queries | V2 fired 10 Madrone / 21 Wigton in 30 d / 3 d. New stuck signal `nm_held_not_summarised`: a held row older than `NM_HELD_ROW_MAX_AGE_H` and still `delivered=0` |
| Summary timer per recipient | `_setup_digest_timers` (D2: every recipient except `life_safety_only`) | `_fire_digest` → `_deliver_digest` | `Digest delivered` INFO; held-row trip-wire above |
| Repeat slot | `_enter_alerting` (D3: life safety only) | repeat loop `:3827`, ack paths | `[audit] repeat` rows. Live check: zero for non-life-safety hazards after deploy |
| Quiet form for home-awake security | `async_notify` (D4) | `_send_companion` / `_send_pushover` quiet branches | audit `route_reason=home_awake_quiet` per send |
| Derived recipients and generation | `nm_derive.derive_recipients` (D6), run after `EVENT_HOMEASSISTANT_STARTED` and on person / mobile_app registry change | every persons reader (§4); `_legacy_matrix_key`; digest timers | NM status attributes `recipients_source`, `derived_recipients`, `derive_misses` |
| Owner phone (INV-LS-OWNER) | same module, resolved lazily at send time if derivation has not run yet | D1.4 owner fallback | WARNING + Repairs issue each time it is used |
| Write-verification severity | `energy_write_verify.py` callers (D7) | NM | `[audit]` rows per hazard; the D7 Live query |
| Generator severity | `energy_circuits.py` `check_alerts` / `energy.py:8490` (D7) | NM | same |

Forward trace:
- A held row goes to the recipient's next morning summary (`NM_HELD_SUMMARY_DEFAULT_TIME`, or their stored morning time).
- A life-safety alert goes to the phone and repeats until acked.
- Home-awake security sends one quiet push.

Actions on alerts are cycle 4.

---

## 4. Site enumeration (the builder re-greps; this list is a hypothesis)

**Recipient readers.** Every `CONF_NM_PERSONS` read goes through `NotificationManager.persons(include_derived=True)`,
a public method that also serves `self._persons()`. The source-grep test covers **the whole package**. It allows
exactly one raw read (the accessor) plus the listed exception.

| Site | Change under D6 | Ruling |
|---|---|---|
| `:1622` security-ack fallback WARNING | yes | uses the accessor; names the owner |
| `:1852` V1 digest-recipient scan | yes | accessor |
| `:2172` delivery loop | yes | accessor |
| `:3609` "Repeats stopped" rows | yes | accessor. It becomes dead for non-life-safety under D3 and stays for life safety |
| `:3827` repeat loop | yes | accessor |
| `:3948` per-person safe word | yes | accessor (derived people have none) |
| `:3995-4007` `_operator_person_entities` (security-ack authority, describe access) | yes | accessor. **The derived list puts the owner first.** `life_safety_only` people are never operators |
| `:4406` companion-action identity | yes | accessor. Derived residents may ack (a life-safety ack stops the repeat for everyone, as a resident's ack does today). Stated trust change |
| `:4561`, `:4570`, `:4579` inbound matchers | no (derived people have no WhatsApp/iMessage/Pushover handle) | accessor; behaviour unchanged |
| `:5405` describe-access residents | yes | accessor, excluding `life_safety_only` |
| `:5475` `_send_reply` | yes | accessor |
| `:5819` `_get_person_cfg` | yes | accessor (then the existing form overlay) |
| `:5860` mute validation | yes | accessor |
| `:6129` `_legacy_matrix_key` | yes | accessor + `self._derive_generation` in the key |
| `:6176` `_migrate_legacy_severity_to_matrix` | yes | accessor |
| `:6343` `_setup_digest_timers` | yes | accessor; skip `life_safety_only`; rebuild on every re-derive |
| `:6908` test notification | yes | accessor |
| `button.py:110-135` mute buttons | no | **Allowed exception:** `persons(include_derived=False)`. Buttons are created at platform setup, and a derived `life_safety_only` person can't be muted for life safety anyway. Recorded as a display/control gap. A derived owner on a fresh install gets no mute button until the form is saved |
| `hvac_override.py:880-907` | not a reader (no `CONF_NM_PERSONS` hit) | recorded |

**Channel-enabled readers.** These go through `self._channel_enabled(ch)`: the stored value if the key is present,
else the derived value. Sites: the `:330-333` map users, `:1557`, `:1563`, `:1574`, `_channel_qualifies` `:6308`,
`_legacy_matrix_key` `:6121`, `_deliver_digest` `:6531-6553`, `_gate_channels_for_notify`.

**Delivery decisions.** `:1845` (V1), `:1890` (silence), `:2213` (V2), the per-channel sends `:2280-2420` (V6),
`:2425` (existing fallback), `:2482` (V3), `:2593` (`_enter_alerting` call), `:3267` (`_enter_alerting`), `:3842`
(repeat DND, which never writes a held row), `:5627` / `:5663` (rate limiter), the router at `:5967`.

**Restored slot.** The boot restore of the active critical (`get_active_critical` reader) must drop a non-life-safety
slot (D3).

---

## 5. Deliverables

### D0: Verify v5.109.13 and today's home-awake shape (read-only, no code)
- **Query 1 (away visit):** per visit, one CRITICAL `exterior_person` row with `matrix_branch=hazard_override`, channel
  `companion,whatsapp`, a `repeat_skipped_one_per_visit` outcome row, and no `[audit] repeat` rows.
- **Query 2 (home awake):** a baseline. Today a home-day exterior_person reaches companion at its producer severity,
  with critical sound if CRITICAL. D4's Live check compares against this.
- **Verify:** pass disposes PERIMETER-ALERT-STORM-AWAY-1 as done. Fail reopens that card. No rebuild here.
- **Discriminates:** repeat rows mean the visit gate failed. Four channels with no repeats means the override wasn't
  read.
- **Live:** the two queries. **Test:** none.

### D1: Make the life-safety floor real
1. Rate limiter: `_channel_ready` and `_take_channel_once` exempt life safety at **severity ≥ HIGH** (today only
   CRITICAL).
2. Silence (C4b, `:1890`): `severity != CRITICAL and not (severity >= HIGH and is_life_safety_hazard(...))`. This
   matches the perimeter safe-word gate.
3. Floor fallback: in the per-person loop, if the hazard is life safety ≥ HIGH, the branch is `legacy_fallback`, and
   the router set is empty, use the first enabled channel with a handle for that recipient. Order:
   `NM_LS_FLOOR_FALLBACK_ORDER` = companion, pushover, whatsapp, imessage. Stored hazard overrides and matrix rows are
   untouched (an INV-LS exception). At Madrone and Wigton this never fires: companion's HIGH floor already qualifies.
4. Owner fallback (INV-LS-OWNER): after the per-person loop, if a life-safety ≥ HIGH alert fired no channel for any
   recipient (and no TTS/lights), send companion to the owner's derived phone service. Log a WARNING and raise the
   Repairs issue `nm_no_life_safety_recipient`. The owner and phone are resolved on demand when derivation hasn't run
   yet. This covers the saved-empty list (operator call), a click-through save with every channel False, and a
   half-saved state.

**Acceptance**
- **Verify:** with the bucket drained by 10 HIGH alerts, a HIGH `water_leak` reaches companion. Before the fix the
  same sequence gives `_overflow_dropped_total += 1` and no send.
- **Verify:** silence on, HIGH `freeze_risk` sends; HIGH `lock_unverified` does not.
- **Verify:** stored companion floor CRITICAL, HIGH leak → companion fires through the fallback, and the audit row says
  `route_reason=ls_floor_fallback`.
- **Verify:** saved `nm_persons=[]`, smoke CRITICAL → owner's phone gets the alert, a WARNING is logged and the Repairs
  issue exists. A `lock_unverified` HIGH under the same config gives no send and no row (empty list respected).
- **Test:** `test_nm_ls_floor.py`:
  - `test_bucket_exempts_ls_high`
  - `test_silence_exempts_ls_high`
  - `test_silence_still_holds_non_ls_high`
  - `test_floor_fallback_ls_high_when_floor_empty`
  - `test_floor_fallback_not_for_explicit_override`
  - `test_owner_fallback_empty_saved_list_ls_only`
  - `test_owner_fallback_repairs_issue`
  - `test_owner_fallback_lazy_before_derive`
  - `test_extra_ls_hazard_covered`
  - Mutation drill on each of the four sites.
- **Live:** both houses: no `ls_floor_fallback` and no owner-fallback rows after deploy (both have companion at HIGH).
  A row there means a stored config is weaker than we read it. The fresh-install path is proven in-suite only. The
  README says so.

### D2: No void (non-life-safety)
All new writes go through one helper, `_queue_summary_row(recipient, ..., queued: set[str])`. `queued` is a per-notify
set created at the top of `async_notify` and shared by every write site below and by the existing `:2425` fallback
(INV-ONE-PER-EVENT). The helper writes the fallback row (`dry_run` = current state) and one audit row with
`bucket_outcome=NM_BUCKET_HELD_FOR_SUMMARY`. It never runs for a life-safety hazard ≥ HIGH (asserted inside it), for a
`life_safety_only` recipient, or for a repeat round.

1. **V1 (settled: keep the early return, move it, write explicitly).**
   - The quiet-hours early return moves from `:1845` to just after the boot-settle and memory-conditioning block. That
     puts it after silence, perimeter silence, dedup and boot-settle, and before TTS/lights and the per-person loop.
   - At the new spot its predicate is unchanged.
   - When it returns, it first calls `_queue_summary_row` for each recipient whose V2 decision would hold. That is
     every recipient with no DND bypass for this alert, except stored `delivery_pref=off` and `life_safety_only`.
   - It still increments `_quiet_suppressions`, now counting held alerts, and the sensor attribute keeps working.
   - Duplicates and silenced alerts therefore never reach the write.
   - Deleting V1 is forbidden: the activity log, `_last_notification`, the counters, the rate-limiter tokens and the
     no-route trip-wire would all change.
   - With `NM_HOLD_FOR_SUMMARY_ENABLED=False` the early return stays at its original `:1845` position with no writes,
     which is byte-identical pre-cycle.
2. **V2:** when `effective_pref == IMMEDIATE` (stored or coerced) and the quiet-hours/no-bypass skip fires, call the
   helper instead of writing a bare `quiet_hours_suppressed` row.
3. **V3, defined exactly.** After all channels are tried for R, nothing succeeded, and either:
   - (a) the router set was non-empty (rate limiter closed, missing handle, or a failed send; any branch, including
     `hazard_override`); or
   - (b) the set was empty and the branch is `legacy_fallback` (floors above severity), with `effective_pref == IMMEDIATE`.

   Then call the helper. An empty set from `hazard_override`, `matrix_default`, a mute, or `class_filter` stays
   `no_channel_fired`. It is an explicit stop, and it is still counted in the summary's no-route line.
4. **V6:** `_send_companion`, `_send_pushover` and `_send_imessage` return `bool` (True when the service call returned
   without raising), as `_send_whatsapp` already does. The loop appends to `fired_for_person` only on True. On False it
   logs the channel row with `NM_DELIVERED_FAILED`. For life safety, a failed send is not held. The repeat engine
   retries and the dead-channel alert reports it. Repeat-path callers ignore the return.
5. **V4:** `get_pending_digest` reads `delivered = 0 AND message != '[audit]' AND dry_run = 0 AND (severity IN
   ('LOW','MEDIUM') OR channel = NM_DIGEST_FALLBACK_CHANNEL)`. `mark_digest_delivered` widens the same way: by channel,
   **never by severity**, and still bounded by `id <= max_id`. HIGH audit rows (`channel` NULL or a fired list) can't
   match. The other existing writer of that channel is "Repeats stopped" (`:3623`, MEDIUM, already read).
6. **V5:** every recipient except `life_safety_only` gets a morning timer at its stored morning time, or
   `NM_HELD_SUMMARY_DEFAULT_TIME`. For a recipient whose stored pref is not digest, `_fire_digest`:
   - reads only rows newer than `now - NM_HELD_LOOKBACK_H`. Older ones are drained by the high-water mark without being
     shown. The measured backlog is 0 rows for any such person at both houses.
   - sends **only when at least one held row exists**, with no heartbeat and no optimizer, music-following or
     room-rules sections. Nothing held means no message, byte-identical.
7. **Trip-wire:** stuck signal `nm_held_not_summarised` when a held row is older than `NM_HELD_ROW_MAX_AGE_H`.
8. **Accepted side effects, stated:**
   - `no_channel_fired` counts and the `nm_no_route` trip-wire input fall, because held V3 cases leave that bucket. A
     lower rate is expected, not a regression.
   - The `bayesian` Weekly Routine Digest (`:8106`), if held, nests inside a morning summary. That is harmless and
     accepted.
   - Wigton's 21 deep-night vehicle alerts move from void to the 08:00 summary. This matches the operator's 12-23
     ruling that cars at night stay in the summary.

HVAC-S10-NOTIFY-UNDELIVERED-1: its LOW residual (`s10_restore_pending`, the switch backstop, restart default-off) is
covered by V3(b) for immediate recipients and by `:2425` for digest ones. Close it on D2's Live check.

**Acceptance**
- **Verify (live shape):** Wigton config, Sleep, digest-pref `person.oji`, HIGH `exterior_vehicle` with image →
  no send, one held fallback row, one `held_for_summary` audit row. The 08:00 summary shows it and marks it
  `delivered=2`.
- **Verify:** the same with `smoke` CRITICAL → sent, repeat slot taken, no held row. With the held branch built before
  the DND floor (the plausible wrong build), smoke shows a held row and no send. The two are visibly different.
- **Verify:** the Wigton overheat fixture (digest-pref MEDIUM) gives exactly one row (no duplicate).
- **Verify:** Madrone override + rate limiter closed for companion and a WhatsApp send failure → one held row (V3a).
- **Verify:** companion raises → audit row is not `accepted`; channel row is `-1`; held row exists.
- **Verify:** an immediate-pref test person with nothing held gets no morning message. With one held row, gets exactly
  that row and no optimizer/music/rules lines.
- **Verify:** dry run → held rows carry `dry_run=1` and the real summary never shows them.
- **Test:** `test_nm_no_void.py`:
  - `test_v2_digest_pref_coerced_high_held` (primary)
  - `test_v2_immediate_pref_held`
  - `test_v1_moved_after_dedup_no_dup_rows`
  - `test_v1_kill_switch_original_position`
  - `test_v3a_override_branch_bucket_closed_held`
  - `test_v3b_legacy_floor_empty_held`
  - `test_explicit_override_empty_not_held`
  - `test_class_filter_not_held`
  - `test_v6_companion_failure_not_fired`
  - `test_v6_pushover_imessage_return_bool`
  - `test_pending_digest_reads_high_fallback_only`
  - `test_mark_widened_by_channel_not_severity`
  - `test_immediate_timer_silent_when_nothing_held`
  - `test_immediate_summary_held_rows_only_no_sections`
  - `test_backlog_lookback_drains_silently`
  - `test_dry_run_held_rows_excluded`
  - `test_ls_never_held_{smoke,co,leak,extra}`
  - `test_repeat_round_no_held_row`
  - `test_held_tripwire`

  Each of V1-V6, the helper, and the reader gets a mutation drill.
- **Live:** after the first night, `bucket_outcome='quiet_hours_suppressed'` since deploy = 0 at both houses. Every
  `held_for_summary` audit row has a fallback row marked `delivered=2` by the next morning summary. The old code would
  show non-zero `quiet_hours_suppressed` after any night with a vehicle at Wigton.

### D3: Page once (only life safety repeats)
1. `_enter_alerting`: if `NM_REPEAT_LIFE_SAFETY_ONLY` and not `is_life_safety_hazard(hazard_type)`, take the existing
   delivered-only branch. That means `acknowledge_matching_notifications(...)`, no slot, no repeat timer, and a log
   line. Life-safety behaviour and its schedule are unchanged.
2. Boot restore: a restored active slot whose hazard is not life safety is acked and dropped, with one INFO log.
3. Non-life-safety CRITICALs have no ack target. Today's ack of a perimeter or Envoy alert becomes unnecessary. A safe
   word or ack with no active slot keeps its current "nothing to ack" reply.

**Acceptance**
- **Verify:** `generator` CRITICAL → one send per channel, rows acked, zero `[audit] repeat` rows after
  `NM_REPEAT_INTERVAL` × 3 in a fake clock. `smoke` CRITICAL → repeats on the existing schedule until acked.
- **Verify:** a non-life-safety CRITICAL while a life-safety slot is active leaves the slot unchanged (existing
  behaviour).
- **Test:** `test_nm_page_once.py`:
  - `test_non_ls_critical_no_slot_no_repeat`
  - `test_ls_critical_repeats_unchanged`
  - `test_extra_ls_hazard_repeats`
  - `test_restore_drops_non_ls_slot`
  - `test_kill_switch_restores_repeat`
  - Mutation drill on the gate.
- **Live:** `[audit]` rows with `route_reason='repeat'` and a non-life-safety hazard since deploy = 0 at both houses
  (Madrone had 838 repeat rounds in 30 days).

### D4: Home and awake security = one quiet push
In `async_notify`, before the panel call: if `hazard_type in NM_SECURITY_HAZARDS` and the house state is in
`NM_HOME_AWAKE_STATES` (`home_day`, `home_evening`, `waking`, `arriving`, `guest`), set `quiet=True`. `home_night`,
`sleep`, `away` and `vacation` are untouched. The existing quiet form then applies:
- no critical sound;
- Pushover at the quiet priority;
- no panel, TTS or lights;
- no `_enter_alerting`.

Severity is unchanged, so routing and recipients are unchanged. The audit `route_reason` is `home_awake_quiet` unless
the caller passed one. The policy lives in NM, the consumer. The perimeter producer still sets severity by house state.

**Acceptance**
- **Verify:** `home_day` + CRITICAL exterior_person → companion payload has no `critical`, no repeat slot, no TTS.
  `away` + the same → critical sound and today's routing. Swapping the state set gives visibly different payloads.
- **Test:** `test_nm_home_awake_quiet.py`:
  - `test_home_day_security_quiet`
  - `test_away_security_loud`
  - `test_sleep_unchanged`
  - `test_ls_never_quieted`
  - `test_kill_switch`
  - Mutation drill.
- **Live:** the next daytime exterior_person at either house has an audit row with `route_reason=home_awake_quiet`, and
  the companion `[audit]` channel row has no repeat rows. Compare with D0 query 2.

### D5: Summary grouped by hazard and place
The grouping key is `(coalesce(hazard_type, title), coalesce(location, ''))` across all rows in one flush. Each group
renders one line: the most recent title, the location, `×N` when N > 1, and the first-last local time.
- Life-safety and security groups come first.
- Diagnostics come last under "House health", where a diagnostic row is `coordinator_id == 'stuck_signal'`.
- All other groups come in between, in time order.
- Rows and marking are unchanged.

**Acceptance**
- **Verify (fixture, exact):** these 6 rows render exactly 3 lines:
  - 3× `stuck_signal`/Garage A with two different titles;
  - 2× `low_humidity` / Office;
  - 1× `circuit_anomaly` / Fridge.

  A wrong key of `(title, location)` gives 4 lines, which tells the two builds apart.
- **Verify:** a single-row group renders exactly as today's line.
- **Test:** `test_nm_digest_grouping.py`:
  - `test_exact_fixture_three_lines`
  - `test_key_is_hazard_not_title`
  - `test_single_row_unchanged`
  - `test_house_health_last`
  - `test_mark_covers_all_grouped_ids`
- **Live:** the next Madrone summary has `×N` lines, and the number of rows marked `delivered=2` by that flush equals
  the sum of N.

### D6: Out-of-box defaults (house that never saved the form)
1. **Derivation (`nm_derive.py`, registry only).**
   - **Owner:** `await hass.auth.async_get_owner()` → `person_state_for_user_id`. If the owner user has no person, the
     owner is "unresolved". A WARNING is logged and no other user is promoted, because a non-owner admin must not get
     security-ack authority.
   - **Residents:** `person.*` with a `user_id` that passes `is_resident`.
   - **Phone service:** mobile_app entries with `data.user_id == person user_id` and a phone OS. Among several, the most
     recently registered (`entry` creation order) wins. The name is `slugify("mobile_app_" + device_name)`, accepted
     only if `has_service("notify", name)`. Each miss is logged and counted in `derive_misses`.
   - **Exact derived dict per person** (stored-shape keys, so every existing reader works):
     ```
     {CONF_NM_PERSON_ENTITY: "person.<id>",
      CONF_NM_PERSON_COMPANION_SERVICE: "notify.mobile_app_<slug>",
      CONF_NM_PERSON_DELIVERY_PREF: NM_DELIVERY_IMMEDIATE,
      CONF_NM_PERSON_DIGEST_MORNING: NM_HELD_SUMMARY_DEFAULT_TIME,
      CONF_NM_PERSON_DIGEST_EVENING_ENABLED: False,
      "_derived": True,
      "_life_safety_only": <False for the owner, True for everyone else>}
     ```
   - **Recipients:** the owner always comes first. A resident without a phone appears only in `derived_recipients`, as
     "no phone app".
2. **When derivation runs.**
   - At `EVENT_HOMEASSISTANT_STARTED` (immediately if HA is already running).
   - On person / mobile_app entity- or device-registry updates, debounced `NM_DERIVE_DEBOUNCE_S`.
   - On options refresh.

   Each run:
   - bumps `self._derive_generation`, which is part of `_legacy_matrix_key`, so the materialized matrix rebuilds;
   - recomputes `self._ls_only_ids`;
   - **cancels and rebuilds the summary timers.**

   Before the first run, `persons()` returns stored or empty. INV-LS-OWNER resolves the owner on demand, so boot is
   covered.
3. **Per-key rules.**
   - `persons()` returns stored `CONF_NM_PERSONS` when the key is present (an empty saved list means "nobody",
     with the life-safety owner fallback), otherwise the derived list.
   - `_channel_enabled("companion")` returns the stored value if present, otherwise True when at least one derived
     recipient has a phone service.
   - Every other channel returns stored, else False (those channels need a key, number or handle that can't be
     derived).
   - **Half-saved states are legal and per key.** Derived persons with stored channels, and stored persons with a
     derived companion enable, each get a test. Life safety is covered by D1.4 in every combination.
4. **Router class filter.** The **first statement** of `_route_for_recipient` returns ∅ when
   `recipient_id in self._ls_only_ids` and the hazard is not life safety (union helper). It runs before the
   materialized/legacy computation and before the `person_cfg is None` early return. `_route_branch_label` returns
   `"class_filter"` for the same test, also as its first check. D2 never holds `class_filter`, and these people get no
   summary timer (INV-LS-ONLY-RESIDENT).
5. **Form defaults.** In `config_flow.py:9706-9780`, each `*_ENABLED` default is `_channel_enabled`'s value when the
   key is absent. The persons step pre-fills the owner and phone service when `CONF_NM_PERSONS` is absent. A
   click-through save therefore stores companion True and the owner.
6. **Known limit (README).**
   - A house that saved the form before this ships, with every channel False, is stored. INV-EXPLICIT keeps it, and
     only D1.4 protects life safety there.
   - The NM status sensor shows `derivation_suggestion` when every stored channel is False and the stored persons list
     is empty.
   - The builder confirms by grep which options steps write `nm_*` keys and lists them in the README.
7. **Visibility.** NM status attributes `recipients_source` (stored / derived / mixed), `derived_recipients`,
   `derive_misses` and `derive_generation`. One INFO log per run.

**Acceptance**
- **Verify (fresh-install harness):** owner + resident with a phone + resident without one.
  - Smoke CRITICAL reaches the owner and the phone resident.
  - HIGH `lock_unverified` reaches the owner only, and the resident has **zero** `delivered=0` rows and no timer.
  - The phone-less resident shows as "no phone app".
- **Verify:** owner installs the phone app after boot → after debounce the generation bumps, the matrix key changes,
  and the next smoke reaches the new phone. Without the generation in the key, smoke reaches only TTS/lights. Distinct.
- **Verify (INV-EXPLICIT):** Madrone and Wigton stored-options fixtures give byte-identical routing for every
  (hazard, severity) in their 30-day logs. The only expected diffs are D3/D4/D1.1-1.2 behaviour, which has separate
  tests.
- **Test:** `test_nm_derive.py`:
  - `test_owner_first`
  - `test_owner_without_person_no_promotion`
  - `test_resident_ls_only`
  - `test_phone_by_registry_user_id_os`
  - `test_tablet_excluded`
  - `test_service_must_exist_counts_miss`
  - `test_derived_dict_exact_keys`

  `test_nm_out_of_box.py`:
  - `test_absent_keys_derive`
  - `test_half_saved_persons_absent`
  - `test_half_saved_channels_absent`
  - `test_saved_empty_list_is_nobody_plus_ls_owner`
  - `test_stored_verbatim_madrone_fixture`
  - `test_stored_verbatim_wigton_fixture`
  - `test_class_filter_first_even_if_person_cfg_none`
  - `test_ls_only_resident_no_held_rows_no_timer`
  - `test_derive_after_started`
  - `test_rederive_rebuilds_timers`
  - `test_generation_in_matrix_key`
  - `test_form_default_companion_true_when_derivable`
  - `test_all_persons_readers_use_accessor_package_wide` (source grep; a trip-wire, not coverage)
  - `test_operator_entities_owner_first`
  - `test_describe_access_excludes_ls_only`

  Mutation drills on the filter, the generation key, timer rebuild and the accessor.
- **Live:** both houses show `recipients_source=stored`, `derive_misses` = the expected count, and routing unchanged:
  the post-deploy companion share of HIGH rows matches pre-deploy. The fresh path is proven in-suite only, as stated in
  the README.

### D7: Do write-verification divergences and generator runs settle by themselves? Then re-grade
**D7a (probe, read-only, first; it gates D7b).** Inputs:
- `ssh ha`: URA DB `notification_log` (30 d: 139 CRITICAL / 8 HIGH / 4 MEDIUM write-verification rows, 66 generator
  CRITICAL rows) and `anomaly_log` (WriteVerifier witness/mismatch rows);
- HA recorder history of the Envoy `charge_from_grid` / `reserve_soc` entities and the generator status entity,
  resolved through the Energy Coordinator's configured role entities (config entry + entity registry), never by name;
- Loki `{job="haos",container="homeassistant"}` WriteVerifier lines.

For each distinct event (about 12 write-verification events, 5 generator runs):
- **Write verification:** time from the first divergence to oracle == commanded, or to strategy desire == oracle
  (STALE retirement, `energy_write_verify.py:1218-1240`), or "never within 6 h". Split by surface and alert_type.
- **Generator:** run start/stop, grid status from Envoy (grid on/off) across the run, and the weekday/time pattern
  (weekly exercise vs outage).

Report: a per-event table plus p50/p90 time-to-converge, written into this plan's §1.3 before D7b is built. A probe
script, not runtime code.

**D7b (producer re-grade, built only on what D7a shows).**
- **Write verification.**
  - A divergence alert waits `WRITE_VERIFY_NM_CONVERGE_WINDOW_S`, set to the probe's p90 × 1.5 and rounded up to 5 min.
  - Converged inside the window: no NM, anomaly row only.
  - Still diverged at the window: HIGH once (one per surface/alert_type/day, existing latch).
  - CRITICAL only for persistent states: still diverged at `WRITE_VERIFY_NM_CRITICAL_AFTER_S`, a self-heal loop, or a
    pending-write stand-down.
  - If D7a shows most events never converge, the window is 0 and only the ladder change ships.
  - Every caller site in §1.1 is enumerated, with old and new severity per alert_type in a table in the build PR.
  - Energy is a cost-and-safety surface. This change is severity-only and does not touch any battery command path.
- **Generator.**
  - Running with the grid up inside the configured or learned exercise window: LOW, summary only.
  - Running with the grid down: CRITICAL once (page-once via D3).
  - Grid status unknown: HIGH.
  - The exercise window comes from D7a. It becomes `GENERATOR_EXERCISE_WINDOW` (rung 1) if fixed, or the existing
    generator config if one exists (the builder greps `energy_const.py` / config_flow generator fields first).

**Acceptance**
- **Verify:** the D7a table is in §1.3 with per-event evidence. D7b's window equals the stated formula applied to it.
- **Verify:** a fake-clock divergence converging at window − 1 s gives no NM. At window + 1 s it gives HIGH. A
  self-heal loop gives CRITICAL.
- **Verify:** generator with grid up at the exercise time gives a LOW summary row. Grid down gives CRITICAL with no
  repeat.
- **Test:** `test_write_verify_regrade.py`:
  - `test_converged_within_window_no_nm`
  - `test_persistent_high_once`
  - `test_self_heal_loop_critical`
  - `test_window_zero_kill_switch`
  - `test_every_caller_site_mapped` (a site table drives the parametrization)

  `test_generator_regrade.py`:
  - `test_exercise_grid_up_low`
  - `test_grid_down_critical`
  - `test_grid_unknown_high`

  Mutation drill per caller site.
- **Live:** over the first two weeks, any write-verification CRITICAL row must name a persistent state (title says
  stand-down/self-heal/persistent). The next weekly generator exercise produces one LOW summary row and no push.

### Follow-up (not this cycle)
SAFETY-OVERHEAT-COOKING-CONTEXT-1. The parked code fan-out cap stays parked (§1.4).

---

## 6. Numbers and knobs (all rung 1 module constants; changing one needs review)
| Knob | Value | Why | Kill switch |
|---|---|---|---|
| `NM_HOLD_FOR_SUMMARY_ENABLED` | True | D2 changes delivery for every producer | False = V1 at its original spot, no held writes, V4/V5 not widened (pre-cycle) |
| `NM_HELD_SUMMARY_DEFAULT_TIME` | "08:00" | matches the persons-step default (`:6352`) | — |
| `NM_HELD_LOOKBACK_H` | 30 | first-summary backlog bound; one missed morning plus slack | — |
| `NM_HELD_ROW_MAX_AGE_H` | 30 | trip-wire threshold | 0 = trip-wire off |
| `NM_LS_FLOOR_FALLBACK_ORDER` | companion, pushover, whatsapp, imessage | phone first (critical-sound capable) | empty tuple = no floor fallback |
| `NM_LS_OWNER_FALLBACK_ENABLED` | True | the operator's 12-23 call | False = no owner fallback (not recommended) |
| `NM_REPEAT_LIFE_SAFETY_ONLY` | True | the operator's 12-23 decision | False = every CRITICAL repeats (pre-cycle) |
| `NM_HOME_AWAKE_STATES` | home_day, home_evening, waking, arriving, guest | "home and awake"; home_night/sleep follow quiet hours | empty set = off |
| `NM_DIGEST_GROUPING_ENABLED` | True | render-only | False = one line per row |
| `NM_DERIVE_DEFAULTS_ENABLED` | True | derivation is safety-relevant | False = absent keys read as today |
| `NM_DERIVE_DEBOUNCE_S` | 10 | registry bursts at boot | — |
| `WRITE_VERIFY_NM_CONVERGE_WINDOW_S` (`energy_const.py`) | from D7a (p90 × 1.5, rounded up to 5 min) | routine divergences that settle should not page | 0 = no wait (pre-cycle timing) |
| `WRITE_VERIFY_NM_CRITICAL_AFTER_S` (`energy_const.py`) | from D7a | persistent divergence | 0 = CRITICAL never escalates by age |
| `GENERATOR_EXERCISE_WINDOW` (only if no existing generator config) | from D7a | weekly self-test is not an outage | empty = every run uses the grid-status rule |

No config-flow fields and no Number entities; cycle 3 owns the screen.

## 7. Non-goals
The one Alerts screen (cycle 3). WhatsApp second-line sender. TTS engine. Actions and "it's me" on alerts (cycle 4).
Producer severity re-grades other than D7. The life-safety set and its repeat schedule. Perimeter house-state severity
and the night-car policy (stays summary, operator 12-23). The code fan-out cap (parked). Writing to either house's
stored options. HA-side notify automations. Overheat thresholds. Mute buttons for derived people.

## 8. Tier
**Tier 3.** Reviews: four framing-disjoint reviews plus framing G, two plan reviews (done; §10), orchestrator mutation
re-run, and the operator checkpoint before deploy. Triggers:
- D1-D4 change the delivery, silence, rate-limit and repeat gates that every producer and the life-safety floor share.
  One mis-ordered branch silences smoke or pages forever.
- D6 threads a derived recipient list through about 20 reader sites (Bug Class #53).
- D7 touches energy producers.

Framings:
- **A (local correctness):** held/fallback/filter arithmetic; D7 ladder.
- **B (integration):** summary flush, mark race, repeat engine, boot restore, re-derive and timer rebuild, options
  refresh.
- **C (per-site mutation):** V1-V6, helper, reader, D1 sites, D3 gate, D4 gate, class filter, generation key, D7 caller
  sites.
- **D (adversarial completeness):** INV-LS / INV-LS-OWNER / INV-NO-VOID / INV-REPEAT-LS-ONLY over the whole NM,
  pre-existing paths included, at config extremes (empty list, all channels off, floors at CRITICAL, half-saved).
- **G (goal fidelity):** the six operator decisions above.

## 9. Still for the operator
1. D7's windows are set from the probe. The plan writes the formula (p90 × 1.5). You will see the D7a table before
   D7b is built. Say so if you want a different margin.
2. Derived residents who get life safety can also ack it from their phone, which stops the repeat for everyone, as a
   configured person's ack does today. Recorded as intended unless you object.

## 10. Plan-review findings and where each is settled
| Finding | Settled in |
|---|---|
| Completeness C1 (INV-LS false via rate limiter / silence / floors) | D1.1-D1.3, INV-LS exceptions |
| Completeness C2 (router early return, matrix key) | D6.4 filter first; D6.2 generation in key; §4 `:6129`, `:6176` |
| Completeness H1 / build C1 (effective, not stored, pref) | D2.2, D2.3, primary test `test_v2_digest_pref_coerced_high_held` |
| Completeness H2 (V6 failed send) | D2.4 |
| Completeness H3 / build H1 (V1 options) | D2.1: keep, move after dedup/silence, explicit write; deletion forbidden; kill switch restores the old spot |
| Completeness H4 (summary must stay silent) | D2.6 |
| Completeness H5 (backlog) | D2.6 lookback; measured backlog 0 |
| Completeness M1 / build H3 (readers, button.py, owner first, trust) | §4 table, package-wide grep test, `button.py` exception |
| Completeness M2 / build restart (timers, ordering) | D6.2 |
| Completeness M3 (dry run) | D2 helper, D2.5 reader |
| Completeness M4 (V4 widening) | D2.5 |
| Completeness M5 (two writers) | D2 helper `queued` set |
| Completeness M6 (weekly digest nesting) | D2.8 accepted |
| Completeness L1-L3 | D2.8; INV-LS dedup exception; D2.1 counter |
| Build C2 (life-safety-only residents summarised) | D6.4 `class_filter`; INV-LS-ONLY-RESIDENT; D2 exclusions |
| Build H2 (derived dict shape) | D6.1 literal dict |
| Build H4 (home-awake quiet push) | D4 + D3 |
| Build M1 (never saved) | D6.6 limit + `derivation_suggestion` |
| Build M2 (half-saved) | D6.3 + tests |
| Build M3 (rate-limited / failed outcomes) | INV-NO-VOID text; D2.3 / D2.4 |
| Build M4 (grouping criterion) | D5 exact fixture |
| Build L1 / L2 | §6 kill switch row; D2.6 lookback |
