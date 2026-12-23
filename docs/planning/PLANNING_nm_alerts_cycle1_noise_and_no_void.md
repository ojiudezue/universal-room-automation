# PLANNING: Alerts cycle 1: noise, no void, out-of-box defaults (NM-ALERTS-SIMPLICITY-1)

Card: NM-ALERTS-SIMPLICITY-1 (`docs/planning/kanban.data.yaml:33236`). Folds HVAC-S10-NOTIFY-UNDELIVERED-1 (parked).
Sources: `AUDIT_nm_alerts_simplicity.md` (§5, §7, §8, §9 items 0+1, §11), `AUDIT_nm_alerts_usage_2026_12_22.md`.
Plan reviews folded: `REVIEW_plan_nm_alerts_cycle1_completeness.md`, `REVIEW_plan_nm_alerts_cycle1_buildpredict.md`,
`REVIEW_plan_nm_alerts_cycle1_rereview.md`. Every CRITICAL, HIGH and MEDIUM is settled in the text below, and §10
shows where each one landed. Rulings the orchestrator made on 2026-12-23 are marked "(orchestrator call)".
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
| Generator producer | REUSE (re-grade) | `energy.py:8488-8496` (`_send_nm_alert`, severity from `check_alerts()` in `energy_circuits.py`; one alert per run, latched by `_alerted_running` ~`:533-542`) |
| Grid status / outage | REUSE, no new reader | `WriteVerifier._grid_outage_active(battery) -> Optional[bool]` `energy_write_verify.py:2350` (used at `energy.py:11195`); `energy_outage_ledger.py`; `OUTAGE_CALENDAR_GENERATOR_SUBSTR` `energy_const.py:3348` |
| Write-verify per-day latch | REUSE + change key | `_maybe_fire_nm` latch `f"{surface}:{alert_type}"` stamped after send, `energy_write_verify.py:1845-1862` |
| Bucket life-safety sites | three today | `_channel_ready` `:5627`, `_take_channel_once` `:5663`, dry-run branch of `_gate_channels_for_notify` `:5784` |
| Companion-action ack allowlist | REUSE + extend | `:4404-4410` (`allowed=configured`) |
| Summary send path | REUSE + fix | `_deliver_digest` `:6533-6545`, `:6562-6584` (only WhatsApp checks its result) |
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

**D7a result (probe run 2026-12-23, full table in `AUDIT_envoy_write_verify_convergence.md`).**
| Mismatch/reverted episode with recorder history | Outcome after the alert |
|---|---|
| 12-16 02:52 charge_from_grid (self-heal + not applied + reverted) | matched at 10 min, reverted 4 min later (transient) |
| 12-16 23:32 reserve_soc | settled at 18 min |
| 12-20 15:59 charge_from_grid | never within 6 h |
| 12-22 02:46 charge_from_grid | never within 6 h |

Eight earlier events predate recorder retention (oldest oracle row 12-15 05:00). Stable self-convergence 1 of 4
(2 of 4 counting the transient); p90 of those that converged about 18 min. **Answer: NO**, an alerted divergence does
not usually settle on its own. D7b ships the ladder only; the settle timer is parked (revival: ≥ 10 episodes with
history show more than half settling). `WRITE_VERIFY_NM_CRITICAL_AFTER_S` = 3600 (the 1 h floor; non-converging
events never converged inside 6 h).
Generator: 12-16 run was `Running` 12:32-12:45 with `grid_enabled` on (exercise, grid up). The outage-ledger cloud
calendar logs generator events only inside off-grid episodes, not exercise runs, so `GENERATOR_EXERCISE_WINDOW` =
Tue/Wed 11:30-13:30 local (midday runs 11-25 Wed, 12-01 Tue, 12-16 Wed).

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
- **INV-LS-OWNER.** If a life-safety alert ≥ HIGH reaches no **per-person** channel, it goes to the owner's derived
  phone service. This holds whatever the stored recipient list or channel enables say, and **whether or not TTS or
  lights fired**: a speaker in an empty house is not the owner. A WARNING is logged and the Repairs issue
  `nm_no_life_safety_recipient` is raised. If the owner has no phone app, the issue says so. For a CRITICAL, the owner
  stays a recipient of that episode until it is acked: the owner gets the repeats and the owner's Acknowledge tap
  counts.
  **Break:**
  - a saved empty `nm_persons`, or a click-through save with every channel False, plus a smoke alarm;
  - the same with TTS enabled;
  - the owner's ack is ignored, or the owner gets no repeat.
- **INV-NO-VOID.** For every recipient R and every non-life-safety alert A that reaches R's routing decision, exactly
  one of these holds:
  - a send call to some channel returned success for R;
  - exactly one summary row for R exists (`delivered=0`, `dry_run` = the current dry-run state), and R's next summary
    reads it;
  - A was stopped by an explicit stop or a duplicate gate.

  The explicit stops are: kill switch, dry run, a stored override or matrix row that sends A nowhere, a mute, a
  **stored** `delivery_pref=off` at any severity (orchestrator call: off means off except life safety, applied the same
  way at V1 and V2), the `life_safety_only` class filter, and an operator silence window (C4b, perimeter safe word).
  The duplicate gates are dedup and boot-settle. The rate limiter is **not** a duplicate gate: a denied token is a
  void. A failed send is a void.
  **Break:**
  - Wigton, Sleep, digest-pref person, HIGH `exterior_vehicle` (V2);
  - a held HIGH row the summary skips (V4);
  - a recipient with no summary timer (V5);
  - companion raises and the audit row says `accepted` (V6);
  - Madrone's companion+WhatsApp override with the rate limiter closed (V3, non-legacy branch).
- **INV-EXPLICIT.** If a key exists in the Coordinator Manager options, routing reads that stored value verbatim.
  Derivation fills only absent keys, and each key is checked separately. There are three named exceptions:
  - INV-LS-OWNER;
  - the life-safety floor fallback in D1.3. This and INV-LS-OWNER act only where the stored config would send a
    life-safety alert to no channel;
  - the D4 home-awake one-quiet-push cap, which sits above a stored security override only while home and awake.

  **Break:** Madrone's or Wigton's routing decision for any (hazard, severity) in the 30-day log differs from
  pre-cycle, except at those named points.
- **INV-ONE-PER-EVENT.** One alert gives each recipient at most one summary row and at most one first-fire call per
  channel. A repeat round never writes a summary row. A caller that retries until delivery (`fire_stuck_signal`) gets
  True once a row is held, so it never re-offers the same event.
  **Break:**
  - V1 holds the row and the per-person loop holds it again;
  - the `:2425` fallback and a new held write both fire;
  - a MEDIUM stuck signal in Sleep writes a held row every dedup window all night.
- **INV-REPEAT-LS-ONLY.** Only alerts that pass `is_life_safety_hazard` take the repeat/ack slot or are re-sent. Every
  other CRITICAL is sent once and its rows are acked at once. Life safety's repeat schedule is unchanged. **Break:**
  a `generator` CRITICAL followed by a repeat round, or a non-life-safety active slot restored at boot that resumes
  repeating.
- **INV-HOME-AWAKE-QUIET.** An `NM_SECURITY_HAZARDS` alert while the house state is in `NM_HOME_AWAKE_STATES` reaches
  each recipient as **exactly one** quiet message on one push channel. The channel is the first of
  `NM_HOME_AWAKE_PUSH_ORDER` the recipient can receive. The message has no critical sound, no siren and no
  panel/TTS/lights, and it is not repeated. This rule sits above a stored hazard override, and only in this home-awake
  case. Away, asleep and home_night keep the override (orchestrator call; the operator's "one quiet push" wins).
  **Break:**
  - a CRITICAL exterior_person in `home_day` at Madrone that also sends WhatsApp;
  - a companion payload with `critical: 1`.
- **INV-LS-ONLY-RESIDENT.** A derived recipient flagged `life_safety_only` receives nothing for a non-life-safety alert:
  no send, no summary row, no summary timer. Every recipient after that person in the loop is still processed.
  **Break:**
  - a HIGH `lock_unverified` that gives that resident a held row;
  - the same alert in quiet hours raising out of the loop so the owner gets nothing.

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
a public method that also serves `self._persons()`. The source-grep test covers **the whole package**.

Its allowlist:
- the accessor;
- `button.py` (below);
- `config_flow.py:9796, 9811, 9832` plus the D6.5 pre-fill: the form that writes the stored value, so it is a writer
  and not a recipient reader;
- `const.py` (definition and comments).

The test fails on any other raw read.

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
1. Rate limiter: all three sites exempt life safety at **severity ≥ HIGH** (today only CRITICAL):
   - `_channel_ready` `:5627`;
   - `_take_channel_once` `:5663`;
   - the dry-run branch of `_gate_channels_for_notify` `:5784`, so dry run reports what production does.
2. Silence (C4b, `:1890`): `severity != CRITICAL and not (severity >= HIGH and is_life_safety_hazard(...))`. This
   matches the perimeter safe-word gate.
3. Floor fallback. Inside the per-person loop, after the normal channel sends for recipient R:
   - It applies when the hazard is life safety ≥ HIGH, the branch is `legacy_fallback`, and nothing fired for R. That
     covers both an empty router set and a non-empty set whose every channel gate was False.
   - It sends **outside the `_channel_gate` guard and outside `_channel_qualifies`**, by calling `_send_<ch>` directly
     with R's handle. It takes no rate-limiter token.
   - The channel is the first in `NM_LS_FLOOR_FALLBACK_ORDER` (companion, pushover, whatsapp, imessage) that is enabled
     (`_channel_enabled`) and has a handle for R.
   - The channel row is logged and the audit row carries `route_reason=ls_floor_fallback`.
   - On a successful send the channel is added to `fired_for_person` and `channels_fired`, so D1.4's owner fallback does not fire again for the same recipient (no double send). Test: `test_floor_fallback_owner_not_double_sent`.
   - Stored hazard overrides and matrix rows are untouched (an INV-LS exception).
   - At Madrone and Wigton this never fires, because companion's HIGH floor already qualifies.
4. Owner fallback (INV-LS-OWNER). After the per-person loop:
   - **Trigger:** a life-safety ≥ HIGH alert fired no per-person channel for any recipient. **TTS and lights do not
     count.**
   - **Send:** `_send_companion` directly to the owner's derived phone service, outside the gate.
   - **Owner resolution:** on demand (`await async_get_owner()` plus the registry phone walk) when derivation hasn't
     run yet.
   - **Episode membership:** for a CRITICAL, the owner id goes into the in-memory `_ls_owner_fallback_ids` for the
     active episode. The repeat loop (`:3827`) sends to `persons() ∪ _ls_owner_fallback_ids`, using the owner's
     derived dict. The companion-action ack allowlist (`:4404-4410`) also admits those ids, so the owner's Acknowledge
     tap acks the episode. The set clears on ack, and on boot.
   - **Repairs issue `nm_no_life_safety_recipient`:** raised with a WARNING on each use. It is deleted when an options
     save leaves at least one recipient with a life-safety route (checked in the options-refresh path), or when the
     next life-safety alert routes normally without the fallback.
   - **Covers:** the saved-empty list (operator call), a click-through save with every channel False, and half-saved
     states.

**Acceptance**
- **Verify:** with the bucket drained by 10 HIGH alerts, a HIGH `water_leak` reaches companion. Before the fix the
  same sequence gives `_overflow_dropped_total += 1` and no send.
- **Verify:** silence on, HIGH `freeze_risk` sends; HIGH `lock_unverified` does not.
- **Verify:** stored companion floor CRITICAL, HIGH leak, real `_gate_channels_for_notify` (no stub) → companion
  fires through the fallback, and the audit row says `route_reason=ls_floor_fallback`. If the fallback is built inside
  the gate guard, nothing is sent, which tells the two builds apart.
- **Verify:** saved `nm_persons=[]`, smoke CRITICAL → owner's phone gets the alert, a WARNING is logged and the Repairs
  issue exists. A `lock_unverified` HIGH under the same config gives no send and no row (empty list respected).
- **Verify:** saved `nm_persons=[]`, **TTS enabled**, smoke CRITICAL → owner's phone still gets it.
- **Verify:** the owner from that fallback gets the next repeat round, and the owner's companion Acknowledge stops the
  repeats. After an options save that adds a recipient, the Repairs issue is gone.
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
  - `test_floor_fallback_real_gate_floor_critical`
  - `test_owner_fallback_with_tts_enabled`
  - `test_owner_fallback_repeats_and_can_ack`
  - `test_repairs_issue_cleared_on_route`
  - `test_dry_run_bucket_exempts_ls_high`
  - Mutation drill on each of the six sites: three bucket sites, silence, floor fallback, owner fallback.
- **Live:** both houses: no `ls_floor_fallback` and no owner-fallback rows after deploy (both have companion at HIGH).
  A row there means a stored config is weaker than we read it. The fresh-install path is proven in-suite only. The
  README says so.

### D2: No void (non-life-safety)
All new writes go through one helper, `_queue_summary_row(recipient, ..., queued: set[str])`. `queued` is a per-notify
set created at the top of `async_notify` and shared by every write site below (INV-ONE-PER-EVENT).

The existing `:2425-2449` digest-pref fallback write **is converted to call the helper**, so it gets the shared set and
`dry_run`. Today it passes no `dry_run` and defaults to 0 (`database.py:4788`).

The helper writes the fallback row (`dry_run` = current state) and one audit row with
`bucket_outcome=NM_BUCKET_HELD_FOR_SUMMARY`, then returns True. Its guards are plain
`if ...: _LOGGER.debug(...); return False` checks at the top. **No `assert`, nothing that can raise into the loop.** It
returns False without writing for:
- a life-safety hazard ≥ HIGH;
- a recipient in `_ls_only_ids`;
- a recipient whose **stored** `delivery_pref` is `off`;
- a repeat round;
- a recipient already in `queued`.

V2 also checks `_ls_only_ids` before calling it.

1. **V1 (settled: keep the early return, move it, write explicitly).**
   - The quiet-hours early return moves from `:1845` to just after the boot-settle and memory-conditioning block. That
     puts it after silence, perimeter silence, dedup and boot-settle, and before TTS/lights and the per-person loop.
   - At the new spot its predicate is unchanged.
   - When it returns, it first calls `_queue_summary_row` for each recipient with no DND bypass for this alert. The
     helper's guards apply the stored-`off` and `life_safety_only` exclusions, the same rule as V2.
   - It still increments `_quiet_suppressions`, now counting held alerts, and the sensor attribute keeps working.
   - **Return value:** if at least one row was held, `async_notify` returns **True**. The alert was delivered to the
     summary, so latch-on-delivery callers (`fire_stuck_signal` `_stuck_signal_nm.py:236-254`, `manager.py:1170`)
     latch and do not re-offer it every dedup window. If nothing was held, it returns False as today.
   - Duplicates and silenced alerts therefore never reach the write.
   - Deleting V1 is forbidden: the activity log, `_last_notification`, the counters, the rate-limiter tokens and the
     no-route trip-wire would all change.
   - With `NM_HOLD_FOR_SUMMARY_ENABLED=False` the early return stays at its original `:1845` position with no writes,
     which is byte-identical pre-cycle.
2. **V2:** when `effective_pref == IMMEDIATE` (stored or coerced) and the quiet-hours/no-bypass skip fires, call the
   helper instead of writing a bare `quiet_hours_suppressed` row.
   - Stored `off` follows one rule at V1 and V2 (orchestrator call): off means off except life safety. The helper
     refuses it. If the helper refused, V2 writes the existing `quiet_hours_suppressed` audit row with
     `route_reason=pref_off`. A stored-off person coerced to IMMEDIATE at HIGH is therefore never held. They still get
     HIGH sends outside quiet hours, which is today's coercion and is unchanged.
3. **V3, defined exactly.** After all channels are tried for R, nothing succeeded, and either:
   - (a) the router set was non-empty (rate limiter closed, missing handle, or a failed send; any branch, including
     `hazard_override`); or
   - (b) the set was empty and the branch is `legacy_fallback` (floors above severity), with `effective_pref == IMMEDIATE`.

   Then call the helper. An empty set from `hazard_override`, `matrix_default`, a mute, or `class_filter` stays
   `no_channel_fired`. It is an explicit stop, and it is still counted in the summary's no-route line.
4. **V6:** `_send_companion`, `_send_pushover` and `_send_imessage` return `bool` (True when the service call returned
   without raising), as `_send_whatsapp` already does. Under dry run they return True, matching `_send_whatsapp`
   `:2908-2910`.
   - The loop appends to **both** `fired_for_person` and `channels_fired` only on True. `channels_fired` feeds the
     activity log and `_emit_nm_dispatch_anomaly` (`:2525`), so a failed send appears in neither.
   - On False the loop logs the channel row with `NM_DELIVERED_FAILED`.
   - For life safety, a failed send is not held. The repeat engine retries, and the dead-channel alert reports it.
   - Repeat-path callers ignore the return.
   - **The same rule applies to `_deliver_digest`** (`:6533-6545`, `:6562-6584`): a channel counts as sent only when
     its helper returns True. If no channel succeeds, `_fire_digest` marks nothing and keeps `_last_digest_flush`, so
     the rows wait for the next flush. The held-row trip-wire then catches a summary channel that stays dead
     (orchestrator call: fixed this cycle).
5. **V4:** `get_pending_digest` reads `delivered = 0 AND message != '[audit]' AND dry_run = 0 AND (severity IN
   ('LOW','MEDIUM') OR channel = NM_DIGEST_FALLBACK_CHANNEL)`. `mark_digest_delivered` widens the same way: by channel,
   **never by severity**, and still bounded by `id <= max_id`. HIGH audit rows (`channel` NULL or a fired list) can't
   match. The other existing writer of that channel is "Repeats stopped" (`:3623`, MEDIUM, already read).
6. **V5:** every recipient except `life_safety_only` gets a morning timer at its stored morning time, or
   `NM_HELD_SUMMARY_DEFAULT_TIME`. For a recipient whose stored pref is not digest, `_fire_digest`:
   - reads only rows newer than `now - NM_HELD_LOOKBACK_H`. Older ones are drained by the high-water mark without being
     shown. The measured backlog is 0 rows for any such person at both houses.
   - if that read is empty but older `delivered=0` rows exist, it drains them with one bounded mark
     (`id <= max(id of rows older than the lookback)`), sends nothing, and logs INFO. The trip-wire therefore can't
     fire forever on rows that will never be shown.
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
  - `test_v1_hold_returns_true_stuck_signal_latches` (two ticks across the dedup window: exactly one held row)
  - `test_ls_only_resident_quiet_hours_no_raise_owner_still_sent`
  - `test_pref_off_same_rule_v1_v2`
  - `test_existing_fallback_routes_through_helper_dry_run`
  - `test_failed_send_not_in_channels_fired`
  - `test_deliver_digest_failure_marks_nothing`
  - `test_old_backlog_drained_once_no_tripwire_loop`

  Each of V1-V6, the helper, the converted `:2425` site, `_deliver_digest` and the reader gets a mutation drill.
- **Live:** after the first night, `bucket_outcome='quiet_hours_suppressed' AND route_reason != 'pref_off'` since
  deploy = 0 at both houses. Neither house stores `off`. Every
  `held_for_summary` audit row has a fallback row marked `delivered=2` by the next morning summary. The old code would
  show non-zero `quiet_hours_suppressed` after any night with a vehicle at Wigton.

### D3: Page once (only life safety repeats)
1. `_enter_alerting`: if `NM_REPEAT_LIFE_SAFETY_ONLY` and not `is_life_safety_hazard(hazard_type)`, take the existing
   delivered-only branch. That means `acknowledge_matching_notifications(...)`, no slot, no repeat timer, and a log
   line. Life-safety behaviour and its schedule are unchanged.
2. Boot restore: a restored active slot whose hazard is not life safety is acked and dropped, with one INFO log.
3. Non-life-safety CRITICALs have no ack target. Today's ack of a perimeter or Envoy alert becomes unnecessary. A safe
   word or ack with no active slot keeps its current "nothing to ack" reply.
4. Wall-panel lease: a page-once CRITICAL's panel lease is released by TTL only. The ack paths that release leases
   (`:4078`, `:4182`) need an active slot. Today's delivered-only branch already behaves this way, so this is accepted.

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
The operator's words win (orchestrator call): **exactly one quiet push per recipient.**

1. In `async_notify`, before the panel call, compute `_home_awake_security`: `hazard_type in NM_SECURITY_HAZARDS`, `not is_life_safety_hazard(hazard_type)` (an operator-added extra life-safety hazard keeps its loud, repeating path), and
   the house state (`coordinator_manager.house_state`) is in `NM_HOME_AWAKE_STATES` (`home_day`, `home_evening`,
   `waking`, `arriving`, `guest`). When it is true, set `quiet=True`. The existing quiet form then applies:
   - no critical sound;
   - Pushover at the quiet priority;
   - no panel, TTS or lights;
   - no `_enter_alerting`;
   - `_row_ack=1`.
2. In the per-person loop, when `_home_awake_security` is true, the recipient's channel set is replaced by **one**
   channel: the first of `NM_HOME_AWAKE_PUSH_ORDER` (companion, then pushover) that is enabled and has a handle for that
   recipient.
   - This sits **above** the router, stored hazard overrides included. Madrone's exterior_person override
     (companion + WhatsApp) gives a single quiet companion push while home and awake.
   - The override still governs away, asleep and home_night, where `_home_awake_security` is false.
   - A recipient with no push channel gets nothing sent. They go through V3(a), so the alert is held for the summary,
     not lost.
3. The audit row's `matrix_branch` is set to `home_awake_quiet`. That is a field the D4 gate owns. The caller's
   `route_reason` (perimeter passes `enriched` etc., `perimeter_alert.py:2083`, `:2139-2140`, `:3924`, `:3982`) is left
   untouched.
4. Severity and recipients are unchanged. The policy lives in NM, the consumer. The perimeter producer still sets
   severity by house state.

**Acceptance**
- **Verify:** Madrone stored options + `home_day` + CRITICAL exterior_person → exactly one send (companion), and the
  payload has no `critical`, no repeat slot, no TTS, no WhatsApp.
- **Verify:** `away` + the same → companion + WhatsApp with critical sound (the override). Swapping the state set gives
  visibly different sends.
- **Test:** `test_nm_home_awake_quiet.py`:
  - `test_home_day_security_one_quiet_push`
  - `test_home_awake_beats_override_madrone_fixture`
  - `test_away_override_unchanged`
  - `test_sleep_unchanged`
  - `test_no_push_channel_held`
  - `test_ls_never_quieted`
  - `test_caller_route_reason_preserved`
  - `test_kill_switch`
  - Mutation drill on the gate and on the one-channel cap.
- **Live:** the next daytime exterior_person at Madrone has an audit row with `matrix_branch='home_awake_quiet'`,
  channel `companion` only, and first-fire rows with `acknowledged=1`. There is no WhatsApp row for it and no
  `[audit] repeat` row. Before the cycle the same event gives `matrix_branch='hazard_override'` and companion,whatsapp
  (D0 query 2).

### D5: Summary grouped by hazard and place
The grouping key is `(coalesce(hazard_type, title), coalesce(location, ''))` across all rows in one flush. Each group
renders one line: the most recent title, the location, `×N` when N > 1, and the first-last local time.
- Life-safety and security groups come first.
- Diagnostics come last under "House health", where a diagnostic row is `coordinator_id == 'stuck_signal'`.
- All other groups come in between, in time order.
- Rows and marking are unchanged.

**Acceptance**
- **Verify (fixture, exact, real row shapes):** these 6 rows render exactly 3 lines. Stuck-signal rows carry
  `hazard_type='stuck_signal'` and `location=<kind>` (`const.py:7190-7191`, `_stuck_signal_nm.py:243-244`).
  - 3× `stuck_signal` / `chatter` with two different titles ("Chattering sensor: Garage A ..." and "Stuck signal
    recovered: chatter");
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
- **Live:** both houses show `recipients_source=stored` and `derive_misses` = N_house, and routing is unchanged.
  N_house is the number of residents (`person.*` with a `user_id`, passing `is_resident`) that have no phone-OS
  mobile_app entry for that user. The validator computes it **before deploy** from `.storage/person`,
  `.storage/auth` and `.storage/core.config_entries`, and writes it into the README. Pass is equality. A
  name-guessing build would count differently. Routing unchanged means:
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

D7a also answers one yes/no question that decides D7b's shape: **does an alerted divergence later converge without
intervention?** The verifier already re-checks before alerting: it alerts only after `DEFAULT_WRITE_VERIFY_WINDOW_S`
plus its sweep. "Alerted-then-converged" means some event's oracle matched the command, or STALE retirement happened,
after its NM row.

**D7a answer (2026-12-23): NO.** See §1.3 and `AUDIT_envoy_write_verify_convergence.md`. Ladder only; timer parked.

**D7b (producer re-grade; its shape is decided by D7a).**

*Always shipped: the severity ladder.* It is applied at the `_maybe_fire_nm` caller sites listed in §1.1, plus
`energy_battery.py:1607`, `:2396` and `energy_write_verify.py:1854` where they use this hazard. The build PR carries
the site → old severity → new severity table.

| Alert type | New severity |
|---|---|
| Not applied / mismatch (first alert) | HIGH |
| Reverted (first alert) | HIGH |
| Battery command failed | HIGH |
| Battery command churn | HIGH |
| Reserve not following URA | HIGH |
| Self-heal loop | CRITICAL |
| Pending-write stand-down | CRITICAL |
| New `persistent_mismatch` | CRITICAL |

- `persistent_mismatch` fires when a surface is still diverged `WRITE_VERIFY_NM_CRITICAL_AFTER_S` after its first
  alert. It is checked on the existing sweep.
- **Escalation is reachable.** `persistent_mismatch` is its own `alert_type`, so the per-day latch
  `f"{surface}:{alert_type}"` (`energy_write_verify.py:1845-1862`) lets HIGH and then CRITICAL both fire on the same
  day. The latch key is otherwise unchanged.
- A CRITICAL sends once (D3).
- Energy is a cost-and-safety surface. The ladder is severity-only and touches no battery command path.

*Settle timer: shipped only if D7a answers yes.* Yes means more than half of alerted events converged on their own
afterwards, at a p90 well under `WRITE_VERIFY_NM_CRITICAL_AFTER_S`. If the answer is no, the alert already fires only
for divergences that outlived the verify window, and the ladder alone ships. The timer is then parked, with D7a's
yes-answer as its revival trigger.

When the timer ships:
- **Hold:** the first `mismatch`/`reverted` alert for a surface is held `WRITE_VERIFY_NM_CONVERGE_WINDOW_S`
  (p90 × 1.5, rounded up to 5 min).
- **Discharge:**
  - At expiry, if still diverged: HIGH, as above.
  - If converged inside the window: no NM, and an anomaly row records the event.
  - A flap (converge, then diverge again) cancels the timer on convergence and starts a fresh window on the new
    divergence.
- **Restart: cleared, not persisted.** The verifier's sweep re-reads the live oracle after boot, so a surface still
  diverged re-enters the hold with a fresh window. The worst case is one window of extra delay. Persisting a pending
  timer would add a second store for a few minutes of saving.
  - The builder must confirm in code that the sweep re-detects a still-diverged surface after restart, using the
    persisted command record.
  - If it doesn't, the timer is **not** built and the ladder alone ships. A timer that loses alerts on restart is not
    allowed.

*Generator.*
- **Grid reader:** grid status comes from the existing `WriteVerifier._grid_outage_active(battery)`
  (`energy_write_verify.py:2350`; True = outage, False = grid up, None = unknown). No new reader.
- **Exercise window:** from the outage ledger's cloud calendar (`energy_outage_ledger.py`,
  `OUTAGE_CALENDAR_GENERATOR_SUBSTR`) if D7a shows it records exercise runs. Otherwise from `GENERATOR_EXERCISE_WINDOW`
  (rung 1: weekday + local time range from D7a).
- **When graded:** once, at the first `running` tick. That is where `_alerted_running` latches, one alert per run.
  There is no settle delay, because alert latency beats precision.

| Grid state at that tick | Inside exercise window | Outside exercise window |
|---|---|---|
| Outage (True) | CRITICAL | CRITICAL |
| Grid up (False) | LOW (summary) | HIGH |
| Unknown (None) | HIGH | CRITICAL |

**Acceptance**
- **Verify:** the D7a table is in §1.3 with per-event evidence and the yes/no answer. The shipped shape matches that
  answer.
- **Verify:** the first mismatch gives HIGH. The same surface still diverged at `WRITE_VERIFY_NM_CRITICAL_AFTER_S`, the
  same day, gives CRITICAL (`persistent_mismatch`). A self-heal loop gives CRITICAL.
- **Verify (timer, only if shipped):**
  - converge at window − 1 s gives no NM, and window + 1 s gives HIGH;
  - a flap restarts the window;
  - after a restart mid-window, a still-diverged surface alerts within one window after boot.
- **Verify:** each of the six generator cells gives its severity. Grid down gives one send and no repeat.
- **Test:** `test_write_verify_regrade.py`:
  - `test_ladder_every_caller_site_mapped` (a site table drives the parametrization)
  - `test_persistent_high_then_critical_same_day`
  - `test_self_heal_loop_critical`
  - `test_persistent_window_zero_never_escalates`

  Only if the timer ships:
  - `test_converged_within_window_no_nm`
  - `test_flap_restarts_window`
  - `test_restart_mid_window_realerts`

  `test_generator_regrade.py`:
  - `test_grid_cell_{outage_in,outage_out,up_in,up_out,unknown_in,unknown_out}`
  - `test_graded_at_first_running_tick`
  - `test_uses_existing_grid_reader`

  Mutation drill per caller site and per generator cell.
- **Live:**
  - Over the first two weeks, every write-verification CRITICAL row is a self-heal loop, a stand-down,
    `persistent_mismatch`, `hardware_noncompliance` or `pending_write_stuck_final`; any other CRITICAL title is a
    failure. (Build review A-MED-3, 2026-12-23: `cloud_write_leg_unavailable` regraded to HIGH (a cloud read outage,
    not a rejected write). `hardware_noncompliance` stays CRITICAL because the battery is proven to ignore the
    commanded reserve, a cost-and-safety fault; `pending_write_stuck_final` stays CRITICAL because it is the last
    rung of the pending ladder, which already demotes its earlier attempts to HIGH.)
  - The next weekly generator exercise with the grid up produces one LOW summary row and no push.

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
| `NM_HOME_AWAKE_PUSH_ORDER` | companion, pushover | "one quiet push": push-capable channels only | empty tuple = quiet form without the one-channel cap |
| `NM_DIGEST_GROUPING_ENABLED` | True | render-only | False = one line per row |
| `NM_DERIVE_DEFAULTS_ENABLED` | True | derivation is safety-relevant | False = absent keys read as today |
| `NM_DERIVE_DEBOUNCE_S` | 10 | registry bursts at boot | — |
| `WRITE_VERIFY_NM_CONVERGE_WINDOW_S` (energy const module) | only if the timer ships: p90 × 1.5 from D7a, rounded up to 5 min | routine divergences that settle should not page | 0 = no hold |
| `WRITE_VERIFY_NM_CRITICAL_AFTER_S` (energy const module) | from D7a (p90 time-to-converge of non-converging events, at least 1 h) | a persistent divergence becomes CRITICAL | 0 = no age escalation |
| `GENERATOR_EXERCISE_WINDOW` (only if the outage calendar doesn't carry exercise runs) | weekday + local time range from D7a | a weekly self-test is not an outage | empty = every grid-up run is "outside" (HIGH) |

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
1. D7a's table and its yes/no answer, settle timer or ladder only, come to you before D7b is built. Nothing else is
   needed from you now.
2. Recorded as intended unless you object: derived residents who get life safety can ack it from their phone. That
   stops the repeat for everyone, as a configured person's ack does today.
3. Recorded as intended unless you object: while home and awake, Madrone's outdoor-person alerts become one quiet
   companion push, with no WhatsApp, even though the 12-22 override says companion + WhatsApp. That is the orchestrator
   call applying your "one quiet push". The override still governs away and asleep.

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
| Re-review H1 (V1 retry rows) | D2.1 return True when held; INV-ONE-PER-EVENT; `test_v1_hold_returns_true_stuck_signal_latches` |
| Re-review H2 (floor fallback gate-blocked) | D1.3 sends outside the gate and floors; real-gate test |
| Re-review H3 (assert on the LS path) | D2 helper guards are return-False; V2 pre-check; INV-LS-ONLY-RESIDENT; no-raise test |
| Re-review H4 (owner fallback TTS clause) | D1.4 trigger counts per-person channels only; INV-LS-OWNER; TTS-enabled acceptance |
| Re-review H5 (owner not in repeat/ack) | D1.4 `_ls_owner_fallback_ids` read by the repeat loop and the ack allowlist; `test_owner_fallback_repeats_and_can_ack` |
| Re-review H6 (latch blocks escalation) | D7b `persistent_mismatch` alert_type; `test_persistent_high_then_critical_same_day` |
| Re-review PARTIAL Comp C1 (third bucket site) / M1 | D1.1 dry-run site `:5784`; six-site drill |
| Re-review PARTIAL Comp H3 | D2.1 (with H1) |
| Re-review PARTIAL Comp M1 / M5 (config_flow allowlist) | §4 allowlist |
| Re-review PARTIAL Comp M3 (existing fallback dry_run) | D2 intro: the `:2425` site routes through the helper |
| Re-review PARTIAL Build C2 (helper guard) | as H3 |
| Re-review PARTIAL Comp H2 (summary path) / M3 | D2.4 `_deliver_digest` (orchestrator call) |
| Re-review M2 (stored off at HIGH) | INV-NO-VOID text; D2 helper guard; D2.2 `pref_off` (orchestrator call: off means off except life safety) |
| Re-review M4 (generator reader, missing cell, timing) | D7b generator: existing reader, six-cell table, graded at the first running tick (orchestrator call) |
| Re-review M6 (D4 live check) | D4.3 `matrix_branch='home_awake_quiet'`; Live check uses it + channel + `acknowledged=1` |
| Re-review M7 (one quiet push) | D4.2 one-channel cap above the override, home-awake only (orchestrator call); INV-HOME-AWAKE-QUIET; INV-EXPLICIT exception; §9.3 |
| Re-review M8 (D7 timer) | D7b conditional on D7a; restart cleared with a re-detect proof or no timer; flap and discharge specified (orchestrator call) |
| Re-review M9 (Repairs clear, derive_misses) | D1.4 clear conditions; D6 Live N_house computed pre-deploy |
| Re-review L1 (panel lease) | D3.4 |
| Re-review L2 (fixture shapes) | D5 fixture |
| Re-review L3 (`channels_fired`) | D2.4 |
| Re-review L4 (old backlog loop) | D2.6 bounded drain |
