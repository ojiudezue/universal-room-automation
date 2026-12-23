# PLANNING: Alerts cycle 1: noise, no void, out-of-box defaults (NM-ALERTS-SIMPLICITY-1)

Card: NM-ALERTS-SIMPLICITY-1 (`docs/planning/kanban.data.yaml:33236`). Folds HVAC-S10-NOTIFY-UNDELIVERED-1 (parked).
Sources: `AUDIT_nm_alerts_simplicity.md` (§5, §7, §8, §9 items 0+1, §11), `AUDIT_nm_alerts_usage_2026_12_22.md`.
Date: 2026-12-22. Code on `develop` HEAD `666b13e63`. Plan only; no code.

Operator decisions (binding, verbatim, 2026-12-22): "1 operator gets alerts by default. Only life safety goes to
others by default" and "2 recommendations is fine" (security while someone is home and awake: one quiet push, no siren,
no repeat).

HVAC STATE_OF_PLAY: not re-read for this plan. The only HVAC touch is HVAC-S10-NOTIFY-UNDELIVERED-1, whose residual is
a pure NM delivery question (the HVAC producers are unchanged). Presence docs: not read; no presence input is touched.
If the builder edits any `hvac*.py` file, it must read the HVAC STATE_OF_PLAY first. This plan does not ask it to.

---

## 0. Shape in one paragraph

Today an alert can disappear in four places inside `NotificationManager.async_notify`, and the morning summary can't
show three of them. Cycle 1 sends every such alert to the recipient's next summary (D1), groups the summary by device so
it stays readable (D2), and on a house where nobody ever saved the NM form, derives recipients and the phone channel from
the registry: the HA owner's person gets everything, every other resident with the phone app gets life safety only (D3).
Stored values are never touched (INV-EXPLICIT). That rule has a consequence. The CRITICAL fan-out cap would change
nothing at either live house today, so this plan recommends a config-only fix for Madrone instead of code (D4,
recommended PARK). D0 checks the v5.109.13 per-visit shape with one query and adds no new work.

---

## 1. Institutional context verified

### 1.1 Greps run and verdicts
| Proposed piece | Verdict | Evidence |
|---|---|---|
| Void site V1: global quiet-hours early return | EXISTS, no row written | `notification_manager.py:1845-1887` (`self._quiet_suppressions += 1; return False`, no audit row, no digest row) |
| Void site V2: per-person DND skip, IMMEDIATE-pref | EXISTS, audit row only | `notification_manager.py:2213-2252` (`bucket_outcome="quiet_hours_suppressed"`, `continue`). All 17 Madrone / 21 Wigton voids are this site (probe §1.3) |
| Void site V3: `no_channel_fired`, IMMEDIATE-pref or non-legacy branch | EXISTS, audit row only | `notification_manager.py:2482-2505`; the digest fallback at `:2425-2449` only covers `delivery_pref==digest AND matrix_branch=="legacy_fallback"` |
| Void site V4: digest reader drops HIGH/CRITICAL | EXISTS | `database.py:4925-4931` `get_pending_digest` filters `severity IN ('LOW','MEDIUM')`, so a HIGH row queued for the summary would never be read |
| Void site V5: no summary timer for IMMEDIATE-pref people | EXISTS | `_setup_digest_timers` `notification_manager.py:6341-6347` skips anyone not `delivery_pref == digest` |
| Digest fallback row | REUSE | `NM_DIGEST_FALLBACK_CHANNEL` row write `notification_manager.py:2443-2448` (NM-NO-CHANNEL-FIRED-1) |
| "N alerts had no route" summary line | REUSE + extend | `_fire_digest` `:6433-6449`, `database.count_no_route_since` `database.py:4980` (counts `no_channel_fired` only, not `quiet_hours_suppressed`) |
| Zero-route trip-wire | REUSE | `_maybe_fire_no_route_tripwire` `notification_manager.py:2573`, hazard `nm_no_route` |
| Summary mark race guard | REUSE unchanged | `mark_digest_delivered(person_id, max_id)` high-water mark `database.py:4938` |
| Summary rendering | REUSE `_format_digest` (extend for grouping) | called `notification_manager.py:6458` |
| Router layering | REUSE unchanged | `_route_for_recipient` `:5967-6075` (mute → hazard override → matrix → legacy floors); repeats use the same router `:3842-3849` |
| Life-safety predicate | REUSE | `is_life_safety_hazard` `domain_coordinators/_nm_cycle_a.py:264`; DND floor `_recipient_bypasses_dnd` `:5932-5965` |
| Owner user | REUSE HA API | `hass.auth.async_get_owner()` (`.venv-ha/.../homeassistant/auth/__init__.py:242-245`) |
| Person for an HA user | REUSE | `person_ids.person_state_for_user_id` (used by `garage_derive._login_person` `garage_derive.py:287-297`) |
| Person's HA user | REUSE | `garage_derive.person_user_id` `garage_derive.py:281` (`person` state `user_id` attribute) |
| Resident rule | REUSE | `is_resident` `domain_coordinators/security_lock_regime.py:193` |
| Person's phone (mobile_app entry) | REUSE | `garage_derive.mobile_app_entries` `:264` + the `user_id` / `os_name in GARAGE_PHONE_OS_NAMES` match at `:343`, `:390` (INV-O5, phones not tablets) |
| Phone notify service name | REUSE HA's rule, not a name guess | HA legacy notify names a target `slugify(f"{prefix}_{name}")` (`notify/legacy.py:284`); mobile_app's targets are keyed by `entry.data["device_name"]` (`mobile_app/notify.py:53-61`). Then verify that `hass.services.has_service("notify", <name>)` is true. The existing picker `config_flow.py:1446-1464` lists services by prefix string. It is a display-only picker and is not used here. |
| Channel defaults off | DEFECT, the target | `config_flow.py:9706-9780`, `default=self._get_current(CONF_NM_*_ENABLED, False)`; runtime reads `self._config.get(CONF_NM_*_ENABLED, False)` (`notification_manager.py:330-333`, `:1557-1574`, `_channel_qualifies` `:6308`) |
| "Life safety only" per recipient | NEW (in-memory only, never stored) | no equivalent after grep of `const.py` (`CONF_NM_PERSON_*`), `config_flow.py` persons step `:9790-9914`, the router. The nearest thing, an all-false hazard override, is per hazard and stored, so it can't serve here. |
| Summary grouping by device | NEW (render-only) | no grouping in `_format_digest`; grep "collapse\|group" in NM digest path: none |
| Void-to-summary marker | REUSE `NM_DIGEST_FALLBACK_CHANNEL` + NEW route_reason constant `NM_ROUTE_REASON_HELD_FOR_SUMMARY` | grep `NM_ROUTE_REASON_` in `notification_manager.py`: existing set has no held/void reason |
| No new CONF_*, no schema change | confirmed | every new value below is a rung-1 module constant; `notification_log` already has `severity`, `channel`, `route_reason`, `delivered` |

### 1.2 Prior plans read
`PLANNING_nm_cycle_c_routing_matrix.md` (router layering; life safety bypasses DND, hard-coded),
`PLANNING_nm_cycle_c2_routing_ui.md` (life-safety list additive-only), `AUDIT_nm_no_channel_fired_2026_11_13.md` and the
NM-NO-CHANNEL-FIRED-1 code it produced (digest fallback row, no-route line, trip-wire), `PLANNING_garage_one_step_turn_on.md`
(derive, explicit wins INV-O1, phones only INV-O5, ready/asks/cannot), `PLANNING_perimeter_alert_storm_and_routing.md`
+ `README_v5.109.13.md` (one alert per visit, hazard override), `PLANNING_safety_nm_refire.md` (latch until ack),
`PLANNING_nm_overhaul_2026_07.md` (life safety repeats ≤ 30 s regardless of settings).

### 1.3 Measured (read-only probes run for this plan, `ssh ha` / `ssh wigton`, `notification_log`, 2026-12-22 ~17:30 CST)
| Question | Madrone | Wigton |
|---|---|---|
| Void rows by site | 7 HIGH + 3 LOW `quiet_hours_suppressed` (`dnd_suppressed_security_image`, V2); 7 LOW `no_channel_fired` (V3) | 21 HIGH `quiet_hours_suppressed` (V2) |
| V1 (global early return) | not measurable from the log (it writes no row). That is a finding; the `_quiet_suppressions` counter is in memory only | same |
| Summary items 30 d vs grouped by (day, title, location) vs by (day, hazard) | 2,617 → 1,174 (-55%) → 328 | 54 → 25 → 8 |
| Non-life-safety CRITICAL per hazard, 30 d | exterior_person 313, envoy_write_verification 12, generator 5 | exterior_person 5 |
| Rows since the 16:04 v5.109.13 restart | one MEDIUM exterior_person → summary; no CRITICAL yet | HIGH exterior_person companion ×3 (accepted) |

**Coordinator fixture (Wigton, 12-22 16:15-17:24):** four Kitchen "Overheat warning" rows (100.2, 114.4, 105.3 F) plus
one low-humidity row, all `channel=digest delivered=0`. These rows are not voids. They are queued and will appear in the
08:00 summary (Wigton's evening summary is off). That is the working behaviour, so D1's tests use this shape as the
should-not-change case: a queued row is never duplicated by the new held-for-summary path. The overheat threshold is a
flat absolute ≥ 100 F (`safety.py:653`, `:2185`). Making it aware of cooking needs room-type context and is not a cheap
fix, so it is a follow-up card (SAFETY-OVERHEAT-COOKING-CONTEXT-1, to be minted at plan approval), not cycle-1 scope.

### 1.4 Config-first
- **CRITICAL fan-out at Madrone:** config already solves it. A hazard override per hazard (the same shape the operator
  set for exterior_person on 12-22) for `envoy_write_verification` and `generator` sends CRITICAL to companion and
  WhatsApp only. That takes two entries and no code (D4).
- **Void:** config can't fix it. V1, V2 and V4 drop or hide rows whatever the settings are.
- **Out-of-box:** config can't fix it. The defaults are in code.

---

## 2. Falsifiable invariants

- **INV-LS.** Under any stored or derived configuration, a `severity ≥ HIGH` alert whose hazard passes
  `is_life_safety_hazard` reaches at least one channel of every recipient who has a reachable channel. During quiet hours
  it is sent immediately, never held for the summary. A CRITICAL one enters the repeat engine. Break: D1's held-for-summary
  branch catches a life-safety alert at V1 or V2; D3's "life safety only" filter drops an extra life-safety hazard because
  it tests the base set instead of the union helper; D3 derives an empty recipient list for a house where the owner has a
  phone.
- **INV-NO-VOID.** For every recipient R and every alert A that reaches R's routing decision, exactly one of these holds:
  a channel fired for R; a summary row for R exists with `delivered=0` and is read by the next `get_pending_digest(R)`;
  or A was stopped by an explicit operator stop (kill switch, dry run, an explicit all-false override or matrix row, a
  mute, `delivery_pref=off`, the "life safety only" class filter), by a duplicate gate (dedup, cooldown, boot-settle,
  bucket), or by an operator silence window. Break: a HIGH exterior_vehicle in Sleep at a house with one IMMEDIATE-pref
  person (V1/V2), or a held HIGH row that `get_pending_digest` filters out (V4), or an IMMEDIATE-pref person who has no
  summary timer (V5).
- **INV-EXPLICIT.** If a key exists in the Coordinator Manager options (`CONF_NM_PERSONS`, any `CONF_NM_*_ENABLED` /
  `_SEVERITY`, overrides, matrix), the router reads that stored value verbatim. Derivation runs only for a key that is
  absent. Break: Madrone's stored floors (Pushover/WhatsApp/iMessage at CRITICAL) or Wigton's stored
  `nm_whatsapp_enabled=false` get replaced by a derived value.
- **INV-ONE-PER-EVENT.** One alert produces at most one summary row per recipient, and one first-fire send per channel
  per recipient. Break: V2 writes a held row and the existing digest-pref fallback at `:2425` writes another for the same
  recipient; or a repeat round during quiet hours writes a held row on every round.

---

## 3. Producer and consumer checks

| Value | Producer (arithmetic, health) | Consumers (file:line, trust vs display) | Fire check |
|---|---|---|---|
| Held-for-summary row (new rows, existing table) | `async_notify` V1/V2/V3 branches; `log_notification(..., NM_DIGEST_FALLBACK_CHANNEL, 0)` + audit row `route_reason=held_for_summary` | `get_pending_digest` `database.py:4911` (display, summary body); `mark_digest_delivered` (state); `count_no_route_since` (display line) | Today V2 fired 10 Madrone / 21 Wigton in 30 d / 3 d. New trip-wire: a held row older than `NM_HELD_ROW_MAX_AGE_H` that is still `delivered=0` raises one `nm_held_not_summarised` stuck signal |
| Summary timer per recipient | `_setup_digest_timers` (today digest-pref only) | `_fire_digest` → `_deliver_digest` (`:6509`) | Fire count = summary deliveries in the log (`Digest delivered` INFO). Wigton: 35/51 rows delivered in 3 d, so healthy |
| Derived recipients | new `nm_derive.derive_recipients(hass, cfg)`; dependencies: `hass.auth` owner (HA core, healthy), `person.*` `user_id` attribute, mobile_app entries (22 at Madrone) | `async_notify` persons loop `:2172`; repeat loop `:3827`; `_gate_channels_for_notify`; `_setup_digest_timers`; ack authority (`:3984-4002` "first tracked person") | Live houses: inert (both store `nm_persons`). Fresh install: a sensor attribute `derived_recipients` on the NM status sensor + one INFO log at setup |
| Derived companion enable | same module; true when key absent AND ≥1 derived recipient has a verified phone service | `_channel_qualifies` `:6308`, `_legacy_matrix_key`, `_deliver_digest` `:6540` | same |
| Grouped summary lines | `_format_digest` | Summary text (display only) | every flush |

Forward trace: a held row → next morning summary at the recipient's time (default `NM_HELD_SUMMARY_DEFAULT_TIME`
08:00) → the person reads it. There's no action button (actions on alerts are cycle 4).

---

## 4. Emission and decision-site enumeration (builder must re-grep; this list is a hypothesis)

`grep -n "_is_quiet_hours()\|NM_BUCKET_NO_CHANNEL_FIRED\|bucket_outcome=\|CONF_NM_PERSONS\|_ENABLED, False" domain_coordinators/notification_manager.py`
- Quiet/void decisions: `:1845` (V1), `:2213` (V2), `:2482` (V3 outcome), `:3842` (repeat DND skip: **must not** write
  held rows, INV-ONE-PER-EVENT; a repeat is a copy of an alert the person already received), `:3898` (TTS repeat, global).
- Persons readers (all must see derived recipients when the key is absent): `:1622`, `:1852`, `:2172`, `:3609`,
  `:3827`, `:3948`, `:4002`, `:4406`, `:4561`, `:4570`, `:4579`, `:5405`, `:5475`, `:5819`, `:6343`. **Route every one
  through one accessor `self._persons()`**; a raw `self._config.get(CONF_NM_PERSONS…)` left behind is Bug Class #53.
  A source-grep test asserts zero raw reads outside the accessor.
- Channel-enabled readers: `:330-333` map, `:1557`, `:1563`, `:1574`, `_channel_qualifies` `:6308`,
  `_legacy_matrix_key` `:6121`, `_deliver_digest` `:6531-6553`, `_gate_channels_for_notify`. **Route through one
  `self._channel_enabled(ch)`** that returns the stored value if the key is present, else the derived value.
- Other senders outside `async_notify` that read `CONF_NM_PERSONS` (repo-wide grep required, e.g. `hvac_override.py:880-907`
  person↔user walk, `security*.py` ack persons). The builder records each one as switched or "not a recipient reader".

---

## 5. Deliverables

### D0: Verify the v5.109.13 per-visit shape (read-only; no code)
One query on each house after the next real away-house visit (card PERIMETER-ALERT-STORM-AWAY-1 is due 12-23 09:00):
per visit, one CRITICAL `exterior_person` row with `matrix_branch=hazard_override`, channel `companion,whatsapp`, no
`[audit]` repeat rows, and a `repeat_skipped_one_per_visit` outcome row.
- **Verify:** pass → dispose that card as done. Fail → it reopens on its own card. Cycle 1 does not rebuild it.
- **Discriminates:** repeat rows present means the visit gate failed. Four channels with no repeats means the override
  was not read (NM-ROUTING-FORM-UNREAD-1 regressed). These are different rows.
- **Live:** the query above. **Test:** none (existing `test_perimeter_visit_gate*.py`).

### D1: No void: every alert that reaches no channel lands in the recipient's next summary
1. V2 (per-person DND skip, IMMEDIATE-pref): keep the audit row, but set `bucket_outcome="held_for_summary"` (new
   constant `NM_BUCKET_HELD_FOR_SUMMARY`) and write one `NM_DIGEST_FALLBACK_CHANNEL` row, `delivered=0`, for that
   recipient. Life safety never reaches this branch because `_recipient_bypasses_dnd` comes first (INV-LS). A test
   proves it.
2. V1 (global early return): before the `return False`, write the same held row for every recipient whose own V2
   decision would hold it. Write it only when `hazard_type` is not life safety, so the shape is exactly V2's. Simplest
   correct form: delete the early return and let the per-person loop decide (V2 then covers it). Before choosing, the
   builder must show that the early return has no other job (the bucket-token "no burn" and panel/TTS side effects:
   `_gate_channels_for_notify` already skips DND-vetoed recipients). If it does, keep it and add the explicit write.
   Record which.
3. V3 implicit no-route: an IMMEDIATE-pref recipient with `matrix_branch == "legacy_fallback"` and no channel fired
   gets the held row. That case is the out-of-box shape: floors above severity. Explicit override/matrix empties and
   mutes are operator intent and stay `no_channel_fired`. They are excluded from INV-NO-VOID and counted in the summary
   line as before.
4. V4: `get_pending_digest` also returns rows where `channel = NM_DIGEST_FALLBACK_CHANNEL` at any severity.
   `mark_digest_delivered` gets the same widening, still bounded by the high-water mark. No other HIGH row can match,
   because real HIGH sends are `delivered=1`.
5. V5: `_setup_digest_timers` gives every recipient a summary timer. IMMEDIATE-pref people get a morning-only timer at
   their stored morning time or `NM_HELD_SUMMARY_DEFAULT_TIME`. `_fire_digest` for an IMMEDIATE-pref person **skips
   the heartbeat**, so that person sees no new "all quiet" message (byte-identical when nothing is held).
6. Dedup with the existing digest-pref fallback: one helper `_queue_summary_row(recipient, ...)` with a per-notify
   entry-reset `_digest_queued` flag (reuse the existing local). Every new write goes through it (INV-ONE-PER-EVENT).
7. Summary line: `count_no_route_since` stays as it is. The held rows show up as real items.
8. Trip-wire: the stuck signal `nm_held_not_summarised` (via `fire_stuck_signal`) fires when a held row is older than
   `NM_HELD_ROW_MAX_AGE_H`. That covers a dead summary timer.

HVAC-S10-NOTIFY-UNDELIVERED-1 fold: its LOW residual (`s10_restore_pending`, the switch backstop, restart default-off)
reaches the summary under item 3 for IMMEDIATE-pref recipients. Madrone is digest-pref, so it was already covered by the
`:2425` fallback. Close that card on D1's live check.

**Acceptance**
- **Verify:** at a house in Sleep, an IMMEDIATE-pref person, HIGH `exterior_vehicle` with an image → no send, one
  `held_for_summary` audit row, one fallback row `delivered=0`. The morning summary lists it, and the row then reads
  `delivered=2`.
- **Verify:** the same case with `smoke` CRITICAL → sent at once, repeat engine entered, **no** held row (INV-LS).
  Under the plausible wrong build (held branch before the DND floor), smoke shows a held row and no send, so the two
  cases are visibly different.
- **Verify:** the Wigton Kitchen overheat fixture shape (digest-pref, MEDIUM, queued at `:2425`) produces exactly one
  summary row, not two (INV-ONE-PER-EVENT).
- **Verify:** a repeat round during quiet hours for a non-life-safety CRITICAL writes no held row.
- **Test:** `test_nm_no_void.py`: `test_v2_dnd_immediate_writes_held_row`, `test_v1_global_quiet_reaches_held_row`,
  `test_v3_legacy_no_route_immediate_held`, `test_explicit_override_empty_not_held`, `test_life_safety_never_held_{smoke,co,leak,extra_hazard}`,
  `test_pending_digest_reads_high_held_row`, `test_mark_delivered_hwm_includes_high_held`, `test_immediate_pref_gets_morning_timer_no_heartbeat`,
  `test_digest_pref_fallback_single_row`, `test_repeat_in_quiet_no_held_row`, `test_held_row_tripwire_fires_after_max_age`.
  Each load-bearing site (V1, V2, V3, V4, V5, helper) gets a mutation drill: neuter it and its named test goes red.
- **Live:** after the first night at Wigton, a deep-night `exterior_vehicle` HIGH that has a `held_for_summary` audit
  row has a matching fallback row, and the 08:00 summary marks it `delivered=2`. Query:
  `bucket_outcome='quiet_hours_suppressed'` count since deploy = 0 at both houses. Under the old code it would be
  non-zero after any night with a vehicle.

### D2: Summary grouped by device
`_format_digest` groups pending rows by (hazard_type or title family, location). It renders one line per group:
"Garage A chatter ×42 (06:10-21:55)". The rows themselves are unchanged and marking is unchanged. Groups are ordered by
class: life-safety/security first, then please-act, then the rest. Diagnostics move into a "House health" block at the
end, using the existing coordinator/hazard fields with no new classification table. That first cut is deliberately
coarse; class re-grading is cycle 2+.
- **Verify:** the Madrone 30-day replay drops from 2,617 items to ≤ 1,174 lines (measured upper bound for this key).
  An item count that doesn't drop means grouping is not wired.
- **Test:** `test_nm_digest_grouping.py`: `test_groups_by_hazard_and_location`, `test_count_and_time_span`,
  `test_single_row_renders_unchanged`, `test_mark_uses_all_grouped_ids`.
- **Live:** the next Madrone summary text has "×N" lines. The count of `delivered=2` rows marked by that flush equals the
  sum of N.

### D3: Out-of-box defaults on a house that never saved the NM form
Scope rule (INV-EXPLICIT): derivation fills only **absent** keys. Both live houses store `nm_persons` and every
`nm_*_enabled`, so D3 changes nothing there. That's intended.
1. New `nm_derive.py` (pure functions, registry only, never an entity-id or name test):
   - owner = `await hass.auth.async_get_owner()` → `person_state_for_user_id` → `person.*`. Fallback when the owner
     has no person: the first admin user with a person, logged and counted.
   - residents = `person.*` with a `user_id`, filtered by `is_resident`.
   - phone service per person = mobile_app entries with `data.user_id == person's user_id` and `os_name` a phone (reuse
     `GARAGE_PHONE_OS_NAMES`). The name comes from HA's legacy rule `slugify("mobile_app_" + device_name)`, accepted only
     if `hass.services.has_service("notify", name)`. If there are several phones, pick the freshest `last_seen`/most
     recent registration; same rule as INV-O5. If there's no phone, the person is "cannot" (no row).
   - result: the owner as a full recipient. Every other resident with a phone becomes a recipient carrying the
     in-memory flag `life_safety_only=True`, `delivery_pref=immediate`.
2. `self._persons()` returns the stored list if `CONF_NM_PERSONS` is present (even an empty list: an explicit "nobody",
   since an empty saved list is operator intent; see Q3). Otherwise it returns the derived list, recomputed on options
   refresh and on `person`/mobile_app registry change (debounced).
3. `self._channel_enabled("companion")` returns the stored value if present. Otherwise it returns True when ≥1 derived
   recipient has a verified phone service. All other channels stay off when absent, because none can be derived (they
   need a key, number or handle).
4. Router: for a recipient with `life_safety_only`, `_route_for_recipient` returns ∅ unless
   `is_life_safety_hazard(hass, hazard)` (the union helper, so extras count). That return counts as an explicit
   class filter and is not a void.
5. Form (`config_flow.py:9706-9780`): the `default=` of each `*_ENABLED` uses `_channel_enabled`'s derived value when
   the key is absent. A house that opens and saves the form without ticking anything keeps the owner on companion. The
   persons step pre-fills the owner and their phone service when `CONF_NM_PERSONS` is absent.
6. Visibility: the NM status sensor gets attributes `recipients_source` (stored/derived) and `derived_recipients`
   (person → channel or "no phone app"). One INFO log at setup.

**Acceptance**
- **Verify (fresh-install fixture, real HA test harness, owner + 2 residents, one without a phone):** smoke CRITICAL
  reaches the owner and the resident with a phone on companion. A HIGH `lock_unverified` reaches the owner only. The
  phone-less resident appears in `derived_recipients` as "no phone app".
- **Verify (INV-EXPLICIT):** a fixture of Madrone's stored options produces a router decision byte-identical to
  pre-cycle for every (hazard, severity) in the 30-day log. Same for Wigton's options.
- **Discriminates:** if derivation leaked into stored houses, the Madrone byte-identity test fails on the
  `whatsapp`/`imessage` HIGH rows (stored floor CRITICAL vs default HIGH). If the life-safety filter used the base set,
  `test_extra_life_safety_hazard_reaches_resident` fails.
- **Test:** `test_nm_derive.py`: `test_owner_from_auth_owner`, `test_resident_life_safety_only`,
  `test_phone_from_registry_not_name`, `test_tablet_excluded`, `test_service_must_exist`, `test_no_owner_person_fallback`;
  `test_nm_out_of_box.py`: `test_absent_keys_derive`, `test_stored_keys_verbatim_madrone_fixture`,
  `test_stored_keys_verbatim_wigton_fixture`, `test_stored_empty_persons_is_explicit`,
  `test_form_default_companion_true_when_derivable`, `test_all_persons_readers_use_accessor` (source grep, a trip-wire, not
  coverage), `test_extra_life_safety_hazard_reaches_resident`, `test_repeat_engine_uses_derived_persons`.
- **Live:** both houses: `recipients_source = stored` and alert routing unchanged (one query: post-deploy companion
  share of HIGH rows matches pre-deploy). There is no live fresh install, so the fresh path is proven in-suite only;
  that will be stated in the README.

### D4: CRITICAL fan-out (recommended: config now, code PARKED)
Marginal-benefit check: under INV-EXPLICIT a code cap on CRITICAL channels reaches no stored house. A fresh install
derives only companion, so a cap has nothing to cut there either. Its effect today is zero, and it would add a new layer
to the router next to life safety. **Recommend:** the operator (or I, with a yes) adds two hazard-override entries on
Madrone, `envoy_write_verification` and `generator`, CRITICAL → companion + WhatsApp, same as the 12-22 exterior_person
entry. Park the code cap with revival trigger: "cycle 2 derives a second messaging channel (WhatsApp second line /
iMessage), so a fresh install can reach 3+ channels".
- **Live (if the config is applied):** the next `generator` / `envoy_write_verification` CRITICAL row has
  `matrix_branch=hazard_override`, channel `companion,whatsapp`.

### Follow-up (not cycle 1)
SAFETY-OVERHEAT-COOKING-CONTEXT-1: Kitchen overheat at 100-114 F (Wigton 12-22) comes from a flat absolute threshold.
It needs a room-type-aware band or cooking context. Mint at plan approval after the adjacency sweep.

---

## 6. Numbers and knobs
| Knob | Value | Rung | Why | Kill switch |
|---|---|---|---|---|
| `NM_HOLD_FOR_SUMMARY_ENABLED` | True | 1 (module const) | D1 changes the delivery path for every producer; a reviewed revert lever | False = pre-cycle (audit row only, no held row; V4/V5 widenings also off) |
| `NM_HELD_SUMMARY_DEFAULT_TIME` | "08:00" | 1 | matches the existing persons-step default morning time `:6352` | none (time) |
| `NM_HELD_ROW_MAX_AGE_H` | 30 | 1 | one missed morning flush plus slack | 0 disables the trip-wire |
| `NM_DIGEST_GROUPING_ENABLED` | True | 1 | render-only | False = one line per row |
| `NM_DERIVE_DEFAULTS_ENABLED` | True | 1 | the safety-relevant derivation must be revertible by review | False = absent keys read as today (False / []) |
No config-flow or Number additions; cycle 3 owns the screen.

## 7. Non-goals
The one Alerts screen (cycle 3); WhatsApp second-line sender; TTS engine; actions/acks on alerts (cycle 4); re-grading
producer severities; changing the life-safety set or its repeat schedule; changing perimeter house-state severity
(whether deep-night vehicle should page while asleep is Q2, and the answer is a separate change); repeat policy for
non-life-safety CRITICAL (Q4); writing to either house's stored options; the HA-side notify automations; overheat
thresholds.

## 8. Tier
**Tier 3** (four framing-disjoint reviews, two plan reviews, operator checkpoint before deploy). Trigger: D1 edits the
quiet-hours branches in `async_notify`, which every producer uses. The life-safety floor sits in the same few lines, so
one mis-ordered branch can stop a smoke page, and that failure is one missed site. D3 changes who receives life-safety
alerts and threads a derived recipient list through 15+ reader sites (Bug Class #53). Tier 2-DB would be the floor
anyway (house-wide delivery semantics). Tier 3 is chosen for the INV-LS risk. Suggested framings: A local correctness
(router/held branch arithmetic); B integration (digest flush, mark race, repeat engine, restart, options refresh);
C per-site mutation (V1-V5, helper, accessor, life-safety filter); D adversarial completeness on INV-LS and INV-NO-VOID
over the whole NM including pre-existing paths; plus framing G (goal fidelity: owner-only default, others life safety).

## 9. Open questions for the operator (genuine)
1. **Q1 (D4):** OK to add the two Madrone hazard overrides (envoy write verification, generator: CRITICAL → push +
   WhatsApp) as a config change, and park the code cap? They produced 212 + 168 phone pushes in 30 days, mostly repeats.
2. **Q2:** Wigton's deep-night vehicle alerts (21 in 3 days) are held while the house sleeps. After D1 they land in
   the 08:00 summary. Audit §5.2 says security while asleep should be loud. Is summary-only right for vehicles at night,
   or should they page? (Answer changes perimeter policy, not this cycle.)
3. **Q3:** if someone saves the NM persons list empty on purpose, D3 treats it as "nobody". Should an empty saved list
   instead fall back to the derived owner, so a house can never end up alerting nobody, including for smoke?
4. **Q4:** after v5.109.13, the remaining push noise is repeats of non-life-safety CRITICAL alerts (envoy writes,
   generator). §5.2 says only life safety repeats. Should that be cycle 1 (one gate at `_enter_alerting`) or wait for
   cycle 4 with the ack actions?
